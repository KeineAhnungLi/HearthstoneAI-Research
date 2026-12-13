"""Train the fixed burn Mage family with the original and new choice holdouts."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random

import torch

from deck_policy import PolicyRunner, encode
from train_deck_policy import evaluate, prepare, train_one, write_json


def read(path):
    return json.loads(path.read_text('utf-8'))


def load_game(source):
    path = Path(source['samples_path'])
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if source.get('samples_sha256', digest) != digest:
        raise ValueError(f'Source changed: {path}')
    return dict(source, samples_sha256=digest,
                rows=[json.loads(line) for line in data.splitlines() if line.strip()])


def is_choice(row):
    inp = row['input']
    return (inp['context']['phase'] == 'choice'
            and inp['legal_actions'][row['target']['action_index']]['kind'] == 'choose')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--previous', type=Path, required=True)
    parser.add_argument('--new', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=1119)
    parser.add_argument('--epochs', type=int, default=12)
    parser.add_argument('--choice-games', type=int, default=16)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Use a new experiment directory')
    args.device = 'cpu'
    args.batch_size = 32
    torch.set_num_threads(4)

    baseline = PolicyRunner(args.previous / 'best.pt')
    prior_manifest = read(args.previous / 'split-manifest.json')['splits']
    splits = {name: [g['match_key'] for g in split['sources']]
              for name, split in prior_manifest.items()}
    old_games = [load_game(g) for split in prior_manifest.values() for g in split['sources']]
    anchor = Counter({card['cardId']: card['count'] for card in baseline.deck['cards']})
    new_games = []
    for row in read(args.new)['replays']:
        summary = read(Path('local/replay-batch') / row['replay_id'] / 'summary.json')
        deck = Counter({card['cardId']: card['count'] for card in summary['recordedDeck']})
        if (row['class_name'] != 'mage' or row['training_scope'] != 'standard'
                or sum((anchor & deck).values()) < .8 * max(sum(deck.values()), sum(anchor.values()))
                or row['match_key'] != summary['source']['matchKey']):
            raise ValueError(f'Unexpected deck, format, or match identity: {row["replay_id"]}')
        new_games.append(load_game({
            'replay_id': row['replay_id'], 'samples_path': row['samples_path'],
            'match_key': row['match_key'], 'source_sha256': summary['sourceSha256'],
            'known_deck': [{'id': card, 'count': count} for card, count in sorted(deck.items())],
        }))
    games = old_games + new_games
    if len({g['match_key'] for g in games}) != len(games):
        raise ValueError('A match appears more than once')
    if len({g['source_sha256'] for g in games}) != len(games):
        raise ValueError('A replay source appears more than once')
    choice_matches = sorted(g['match_key'] for g in new_games if any(map(is_choice, g['rows'])))
    if not 0 < args.choice_games < len(choice_matches):
        raise ValueError('Insufficient new games with choice labels')
    splits['choice_holdout'] = random.Random(args.seed).sample(choice_matches, args.choice_games)
    withheld = set(splits['choice_holdout'])
    splits['train'] += sorted(g['match_key'] for g in new_games if g['match_key'] not in withheld)

    # Keep the same exact anchor deck for both policies in SoloStone.
    group = dict(baseline.deck, games=games, raw_samples=sum(len(g['rows']) for g in games))
    group.pop('variants', None)
    prepared = prepare(group, args.seed, fixed_partitions=splits)
    raw, manifest = prepared
    if len(raw['test']) != prior_manifest['test']['usable_decisions']:
        raise ValueError('The original holdout decision count changed')
    write_json(args.output / 'partition-plan.json', {
        'previous': str(args.previous), 'new_index': str(args.new),
        'seed': args.seed, 'match_keys': splits,
        'choice_benchmark_used_for_checkpoint_selection': False,
        'usable_decisions': {name: len(rows) for name, rows in raw.items()},
        'train_choice_decisions': sum(row['input']['context']['phase'] == 'choice' for row in raw['train']),
    })
    result = train_one(group, args, prepared=prepared)
    contender = PolicyRunner(result['checkpoint'])
    comparison = {}
    for split in ('test', 'choice_holdout'):
        rows = raw[split]
        if split == 'choice_holdout':
            rows = [row for row in rows if row['input']['context']['phase'] == 'choice']
        comparison[split] = {}
        for name, policy in (('previous', baseline), ('expanded', contender)):
            features = [encode(row['input'], policy.vocab, row['label']) for row in rows]
            metrics, predictions = evaluate(policy.model, features, rows, 'cpu', 32, {})
            comparison[split][name] = metrics
            write_json(args.output / f'{split}-{name}-predictions.json', predictions)
    write_json(args.output / 'comparison.json', comparison)
    write_json(args.output / 'results.json', [result])


if __name__ == '__main__':
    main()
