"""Continue the registered DH PPO B run using its original trainer and reference."""
from collections import Counter
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace
import json
import msvcrt
import sys

STAGE = Path(__file__).resolve().parent
ROOT = Path.cwd().resolve()
OLD = ROOT / 'local/dh-next-1130'
sys.path[:0] = [str(STAGE), str(OLD), str(ROOT)]
import run_5080 as original

ppo = original.ppo
read = original.read
digest = original.digest
START = 10016
GATE = START + 256
TARGET = 20032
EVAL_SEEDS = tuple(range(81720003, 81720043))


def setup():
    freeze = read(OLD / 'freeze.json')
    if freeze['ruleset'] != '37.0.2-standard-v3':
        raise ValueError('The original engine release differs')
    for relative, expected in freeze['files'].items():
        if digest(OLD / relative) != expected:
            raise ValueError(f'Frozen file differs: {relative}')
    old_out = OLD / 'ppo-b'
    protocol_path = old_out / 'protocol.json'
    protocol = read(protocol_path)
    baseline = old_out / f'policy-{START}.pt'
    complete = old_out / 'latest.pt'
    anchor = OLD / 'initial/b.pt'
    checkpoint = original.torch.load(complete, map_location='cpu', weights_only=True)
    policy = original.torch.load(baseline, map_location='cpu', weights_only=True)
    torch = original.torch
    if (checkpoint['scale_games'] != START or policy['scale_games'] != START
            or checkpoint['scale_protocol'] != protocol or policy['scale_protocol'] != protocol
            or checkpoint['scale_receipt'] != read(old_out / f'update-{START:06d}.json')
            or not checkpoint['scale_critic'] or not checkpoint['scale_optimizer']['state']
            or not len(checkpoint['model']) == len(policy['model'])
            or any(not torch.equal(t, policy['model'][k]) for k, t in checkpoint['model'].items())):
        raise ValueError('Original B latest.pt does not match the registered 10,016-game B')
    opponents = dict(original.TRAIN)
    copies = read(original.SOURCE / 'seeds-1124-1125/1124/imitation-checkpoints.json')
    for family in ('demonhunter', 'blood_dk'):
        opponents[family + '_replica1124'] = Path(copies[family])
    hashes = {name: digest(p) for name, p in opponents.items()}
    if list(opponents) != protocol['opponent_order'] or hashes != protocol['opponents']:
        raise ValueError('Training opponent pool differs from original PPO B')
    field = {n: Path(p) for n, p in read(original.OLD / 'paired-verify-panel.json')['paths'].items()}
    field_hashes = {n: digest(p) for n, p in field.items()}
    if field_hashes != freeze['eval_hashes'] or set(hashes.values()) & set(field_hashes.values()):
        raise ValueError('Unexpected or non-independent evaluation pool')
    if set(EVAL_SEEDS) & set(original.EVAL_SEEDS) or min(EVAL_SEEDS) <= protocol['seed'] + TARGET + 8_000_000:
        raise ValueError('Evaluation seed overlap')
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA unavailable')
    manifest = dict(ruleset=freeze['ruleset'], start=START, gate=GATE, target=TARGET,
                    evaluation_seeds=list(EVAL_SEEDS), evaluation_opponents=field_hashes,
                    complete_checkpoint=digest(complete), baseline_checkpoint=digest(baseline),
                    bc_reference=digest(anchor), original_protocol=protocol)
    saved = STAGE / 'continuation-protocol.json'
    if saved.exists() and read(saved) != manifest:
        raise ValueError('Continuation manifest differs')
    ppo.write_json(saved, manifest)
    out = STAGE / 'ppo-b'
    out.mkdir(exist_ok=True)
    if not (out / 'latest.pt').exists():
        if any(p.name != 'protocol.json' for p in out.iterdir()):
            raise ValueError('Checkpoint missing from a nonempty continuation')
        tmp = STAGE / 'initial-checkpoint.tmp'
        copyfile(complete, tmp)
        if digest(tmp) != manifest['complete_checkpoint']:
            raise ValueError('Full checkpoint copy failed hash validation')
        copyfile(protocol_path, out / 'protocol.json')
        tmp.replace(out / 'latest.pt')
    ppo.TOOLS.update(original.DISABLED)
    args = {key: protocol[key] for key in (
        'rollout_batch', 'workers', 'minibatch', 'max_steps', 'device', 'seed', 'epochs', 'lr',
        'critic_lr', 'reference_kl', 'entropy', 'gae_lambda')}
    if protocol['tools'] != ppo.TOOLS or protocol['workers'] != 8 or protocol['rollout_batch'] != 32:
        raise ValueError('Training tools or worker/batch counts differ')
    return SimpleNamespace(checkpoint=anchor, bridge=original.BRIDGE, opponent=opponents,
                           output=out, **args), baseline, field


def verify(out, stop):
    outcomes = Counter()
    replaced = 0
    retried = 0
    fault_examples = []
    for end in range(START + 32, stop + 1, 32):
        receipt = read(out / f'update-{end:06d}.json')
        games = receipt['games']
        if receipt['completed'] != end or [g['ordinal'] for g in games] != list(range(end-32, end)):
            raise ValueError(f'Unexpected ordinals ending at {end}')
        for game in games:
            outcome = game['outcome']
            if outcome not in ppo.REWARD:
                raise ValueError('Nonterminal result')
            outcomes[outcome] += 1
            errors = game.get('retry_errors', [])
            rerolls = game.get('discarded_engine_faults', [])
            retried += len(errors)
            replaced += len(rerolls)
            if errors or rerolls:
                fault_examples.append({k: game[k] for k in (
                    'ordinal','seed','opponent','retry_errors','discarded_engine_faults') if k in game})
    return dict(valid=sum(outcomes.values()), cumulative=stop, outcomes=dict(outcomes),
                replaced_seeds=replaced, retry_errors=retried, fault_examples=fault_examples)


def main():
    original.torch.set_num_threads(1)
    with (STAGE / 'driver.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        args, baseline, field = setup()
        print('Preflight passed: original checkpoint, critic, Adam and reference verified', flush=True)
        for stop in (GATE, TARGET):
            args.games = stop
            ppo.train(args)
            report = verify(args.output, stop)
            if report['valid'] != stop - START:
                raise RuntimeError('Incomplete continuation')
            ppo.write_json(STAGE / f'training-{stop}.json', report)
        models = {'old': baseline, 'new': args.output / f'policy-{TARGET}.pt'}
        panel = {n:dict(name=n, path=str(p), class_name=original.CLASSES[n], guard=False)
                 for n, p in field.items()}
        switches = {k:v for k,v in original.DISABLED.items()
                    if k not in ('auto_rank_tools','opponent_prevent_early_end')}
        prior_results = STAGE / 'evaluation/results.json'
        failure_archive = STAGE / 'evaluation/first-pass-failures.json'
        if prior_results.exists() and not failure_archive.exists():
            ppo.write_json(failure_archive, [g for g in read(prior_results)['games']
                                            if 'model_result' not in g])
        original.evaluate(STAGE / 'evaluation', 8, paired_field=(models, panel, EVAL_SEEDS),
                          tools=switches, dll=args.bridge)
        from paired_report import report
        report(STAGE)


if __name__ == '__main__':
    main()

