"""Initialize a deeper DeckPolicy with the exact frozen policy as its starting function."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import torch

from deck_policy import DeckPolicy, PolicyRunner, collate, encode


LOCAL = Path(__file__).resolve().parent / 'local'
SOURCE = LOCAL / 'family-baselines-1124/random/1123/demonhunter-33b9e1385a35/best.pt'
OUTPUT = LOCAL / 'dh-scale-ppo-1124/initial/deep.pt'


def source_samples(path):
    if path.is_file():
        return path
    # Manifests copied to a second Windows machine can retain the collecting machine's prefix.
    if 'local' in path.parts:
        return LOCAL.joinpath(*path.parts[path.parts.index('local') + 1:])
    return path


def probes(source, games):
    manifest = json.loads((source.parent / 'split-manifest.json').read_text('utf-8'))
    samples = []
    for game in manifest['splits']['train']['sources'][:games]:
        path = source_samples(Path(game['samples_path']))
        with path.open(encoding='utf-8') as stream:
            rows = [json.loads(line)['input'] for line in stream if line.strip()]
        if not rows:
            raise ValueError(f'No training observations for {game["replay_id"]}')
        # Sample different points in the game; always include offered mulligan/choice phases.
        indices = {0, len(rows) // 2, len(rows) - 1}
        for phase in ('mulligan', 'choice'):
            first = next((i for i, row in enumerate(rows) if row['context']['phase'] == phase), None)
            if first is not None:
                indices.add(first)
        for i in sorted(indices):
            inp = rows[i]
            inp['context']['knownDeck'] = game['known_deck']
            samples.append((game['match_key'], inp))
    if not samples:
        raise ValueError('Training partition supplied no probe observations')
    return samples


def grow(source_state, layers):
    base_config = source_state['model_config']
    if layers <= base_config['layers']:
        raise ValueError(f'New depth must exceed {base_config["layers"]}')
    config = dict(base_config, layers=layers)
    model = DeckPolicy(len(source_state['vocab']), **config)
    new_layers = range(base_config['layers'], layers)
    expected = {
        f'encoder.layers.{i}.{name}' for i in new_layers
        for name in model.encoder.layers[i].state_dict()
    }
    unused = model.load_state_dict(source_state['model'], strict=False)
    if unused.unexpected_keys or set(unused.missing_keys) != expected:
        raise ValueError(f'Unexpected checkpoint layout: {unused}')
    with torch.no_grad():
        for i in new_layers:
            block = model.encoder.layers[i]
            if not block.norm_first:
                raise ValueError('Identity expansion requires pre-norm residual blocks')
            # Both residual branches initially add zero. Their independent random
            # input projections allow their output weights to learn immediately.
            for output in (block.self_attn.out_proj, block.linear2):
                output.weight.zero_()
                output.bias.zero_()
    return model.eval(), config


@torch.inference_mode()
def verify(original, expanded, samples):
    checked_actions = same_action = 0
    max_logit_delta = max_probability_delta = 0.
    phases = Counter()
    for _, inp in samples:
        batch = collate([encode(inp, original.vocab)], 'cpu')
        mask = batch['mask'][0]
        before, after = (model(batch)[0][mask] for model in (original.model, expanded))
        torch.testing.assert_close(before, after, atol=1e-6, rtol=0)
        if before.argmax().item() != after.argmax().item():
            raise ValueError('Expansion changed the top legal action')
        same_action += 1
        checked_actions += int(mask.sum())
        phases[inp['context']['phase']] += 1
        max_logit_delta = max(max_logit_delta, float((before - after).abs().max()))
        max_probability_delta = max(max_probability_delta,
                                    float((before.softmax(0) - after.softmax(0)).abs().max()))
    return dict(split='train', games=len({match for match, _ in samples}), observations=len(samples),
                phases=dict(phases), legal_actions=checked_actions, same_top1=same_action,
                max_abs_logit_delta=max_logit_delta, max_abs_probability_delta=max_probability_delta)


def run(args):
    source, output = args.source.resolve(), args.output.resolve()
    if source == output or args.probe_games < 1:
        raise ValueError('Use a distinct output checkpoint and at least one training game')
    torch.manual_seed(args.seed)
    original = PolicyRunner(source)
    state = torch.load(source, weights_only=True, map_location='cpu')
    expanded, config = grow(state, args.layers)
    design = dict(source_sha256=sha256(source.read_bytes()).hexdigest(), source_config=state['model_config'],
                  target_config=config, initial_seed=args.seed, method='identity_residual_depth_v1')
    samples = probes(source, args.probe_games)
    output.parent.mkdir(exist_ok=True, parents=True)
    if output.exists():
        previous = torch.load(output, weights_only=True, map_location='cpu')
        if previous.get('expansion') != design or previous.get('ppo_updates') != 0:
            raise FileExistsError(f'Different checkpoint already exists: {output}')
        expanded.load_state_dict(previous['model'])
    check = verify(original, expanded, samples)
    if not output.exists():
        checkpoint = dict(state, model=expanded.state_dict(), model_config=config,
                          expansion=design, ppo_updates=0)
        with NamedTemporaryFile(dir=output.parent, suffix='.pt', delete=False) as file:
            tmp = Path(file.name)
        try:
            with tmp.open('wb') as file:
                torch.save(checkpoint, file)
            try:
                tmp.rename(output)
            except FileExistsError:
                existing = torch.load(output, weights_only=True, map_location='cpu')
                if existing.get('expansion') != design or existing.get('ppo_updates') != 0:
                    raise
        finally:
            tmp.unlink(missing_ok=True)
    report = dict(**design, source_parameters=sum(p.numel() for p in original.model.parameters()),
                  expanded_parameters=sum(p.numel() for p in expanded.parameters()),
                  checkpoint_sha256=sha256(output.read_bytes()).hexdigest(), check=check)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    with NamedTemporaryFile(dir=output.parent, mode='w', encoding='utf-8', delete=False) as file:
        file.write(text + '\n')
        tmp = Path(file.name)
    tmp.replace(output.with_suffix('.json'))
    print(text)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=SOURCE)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--layers', type=int, default=4)
    parser.add_argument('--seed', type=int, default=112411)
    parser.add_argument('--probe-games', type=int, default=8)
    torch.set_num_threads(2)
    run(parser.parse_args())
