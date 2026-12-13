"""Compare random and shared-policy initialization for the frozen Blood DK split."""
import argparse
from pathlib import Path
from types import SimpleNamespace

import torch

from evaluate_blood_dk_field import entrants, run
from run_burn_mage_transfer import DK_OUT, GENERAL, LOCAL, OUT, prepare_specialist
from train_deck_policy import digest, train_one
from train_ranked_policies import read, write


OUTPUT = LOCAL / 'blood-dk-initialization-1123'
BASE = OUT / 'general/models/all-standard-shared/best.pt'
TRAIN_SEEDS = (1123, 1124, 1125)
GAME_SEEDS = (963211, 963223, 963251)
OPPONENTS = {
    'aggressive': 'b33f6108c475',  # Quest Demon Hunter
    'tempo': 'a5b7bd5d9149',       # Spell Shaman
    'control': '56c56fbd867a',     # Blood DK
    'combo': '999af4129843',       # Burn Mage
}


def policy_runs():
    for seed in TRAIN_SEEDS:
        for arm in ('random', 'pretrained'):
            yield f'{arm}-{seed}', arm, seed


def train(threads):
    frozen_path = DK_OUT / 'frozen-split.json'
    frozen = read(frozen_path)
    shared_split = BASE.parent / 'split-manifest.json'
    shared_games = read(shared_split)['splits']
    shared_train = {g['match_key'] for g in shared_games['train']['sources']}
    holdout = {g['match_key'] for g in frozen['deathknight'] if g['split'] != 'train'}
    if shared_train & holdout:
        raise ValueError('Shared training overlaps the frozen Blood DK holdout')
    group, prepared, cleaned = prepare_specialist(
        frozen, 'deathknight', read(GENERAL / 'turn-replacements.json'))
    fingerprint = group['fingerprint']
    sample_hashes = {g['replay_id']: digest(g['samples_path']) for g in group['games']}
    protocol = {
        'frozen_split_sha256': digest(frozen_path), 'pretraining_split_sha256': digest(shared_split),
        'base_sha256': digest(BASE), 'holdout_overlap': 0, 'sample_sha256': sample_hashes,
        'cleaning': dict(cleaned), 'training_seeds': list(TRAIN_SEEDS),
        'game_seeds': list(GAME_SEEDS), 'opponents': OPPONENTS,
        'code_sha256': {name: digest(Path(__file__).with_name(name)) for name in
                        ('blood_dk_initialization.py', 'train_deck_policy.py', 'deck_policy.py',
                         'run_burn_mage_transfer.py', 'evaluate_blood_dk_field.py')},
    }
    path = OUTPUT / 'training-protocol.json'
    if path.exists() and read(path) != protocol:
        raise ValueError('Existing experiment uses a different protocol')
    write(path, protocol)
    torch.set_num_threads(threads)
    for key, arm, seed in policy_runs():
        out = OUTPUT / 'models' / key
        if (out / f'deathknight-{fingerprint}/metrics.json').exists():
            continue
        print(key, flush=True)
        source = {'architecture_checkpoint' if arm == 'random' else 'initial_checkpoint': BASE}
        args = SimpleNamespace(output=out, seed=seed, epochs=6, batch_size=72, device='cpu')
        train_one(group, args, prepared=prepared, learning_rate=0.00012, **source)


def evaluate(workers, part, parts, summarize):
    torch.set_num_threads(1)
    _, roster = entrants()
    field = {style: roster[key] for style, key in OPPONENTS.items()}
    dk = {key: next((OUTPUT / 'models' / key).glob('*/best.pt')) for key, _, _ in policy_runs()}
    run(OUTPUT / 'paired', workers, part=part, parts=parts, summarize=summarize,
        paired_field=(dk, field, GAME_SEEDS))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('train', 'evaluate'))
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--workers', type=int, default=6)
    parser.add_argument('--parts', type=int, default=3)
    parser.add_argument('--part', type=int)
    parser.add_argument('--summarize', action='store_true')
    args = parser.parse_args()
    if args.mode == 'train':
        train(args.threads)
    else:
        evaluate(args.workers, args.part, args.parts, args.summarize)
