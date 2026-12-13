"""Train one fixed-anchor Mug Shaman policy from the all-class public corpus."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import torch

from clean_mulligan_dataset import clean_rows
from train_deck_policy import prepare, train_one, write_json


ANCHOR = 'd91dbbf81e71'


def read(path):
    return json.loads(Path(path).read_text('utf-8'))


def reuse_verified_rows(rows):
    kept = []
    reports = []
    for row in rows:
        if row['input']['context']['phase'] != 'mulligan':
            kept.append(row)
            continue
        meta = row['meta']
        proof = meta.get('label_evidence') or {}
        verified = (proof.get('zone_returns_verified') and proof.get('expected_replace_entities') is not None
                    and proof.get('expected_replace_entities') == proof.get('returned_entities'))
        reports.append({'replay_id': meta['replay_id'], 'decision_id': meta['decision_id'],
                        'status': 'cleaned' if verified else 'rejected', 'evidence': proof,
                        'issues': [] if verified else ['mulligan_zone_return_mismatch']})
        if verified:
            kept.append(row)
    return kept, reports


def build_group(index, composition, output, card_class='shaman', anchor_id=ANCHOR, *,
                verify_summary=True, use_verified=False, reserved_sources=None):
    families = read(composition)['families']
    family = next(f for f in families if f['class_name'] == card_class and f['anchor'] == anchor_id)
    anchor = Counter({c['cardId']: c['count'] for c in family['representative_cards']})
    games = []
    audits = []
    raw_hands = 0
    for row in read(index)['replays']:
        if row['class_name'] != card_class or row['training_scope'] != 'standard':
            continue
        rid = row['replay_id']
        if reserved_sources and row['match_key'] in reserved_sources and rid not in reserved_sources[row['match_key']]:
            continue
        summary = read(Path('local/replay-batch') / rid / 'summary.json')
        deck = Counter({c['cardId']: c['count'] for c in summary['recordedDeck']})
        if 5 * sum((anchor & deck).values()) < 4 * max(anchor.total(), deck.total()):
            continue
        source = summary['source']
        if not source.get('matchKey') or not source.get('recorderKey'):
            raise ValueError(f'Missing match or recorder identity: {rid}')
        if row['match_key'] != source['matchKey'] or row['source_sha256'] != source['sha256']:
            raise ValueError(f'Source identity changed: {rid}')
        original = Path(row['samples_path'])
        data = original.read_bytes()
        rows = [json.loads(line) for line in data.splitlines()]
        raw_hands += sum(r['input']['context']['phase'] == 'mulligan' for r in rows)
        if use_verified:
            rows, reports = reuse_verified_rows(rows)
        else:
            rows, reports = clean_rows(rows, read(Path('local/replays') / f'{rid}.ssr.json'))
        audits.extend(reports)
        for sample in rows:
            meta = sample['meta']
            checkpoint = meta.get('checkpoint')
            if not use_verified and checkpoint and not Path(checkpoint).is_absolute():
                meta['checkpoint'] = str((original.parent / checkpoint).resolve())
            if sample['input']['context']['phase'] == 'mulligan':
                evidence = meta['label_evidence']
                if not evidence['zone_returns_verified'] or (
                    not use_verified and evidence['cleaning_source'] != 'recorded_choice_and_zone_return'
                ):
                    raise ValueError(f'Unverified opening hand: {rid}')
                context = sample['input']['context']
                cards = {c['ref']: c['id'] for c in context['entities']}
                if any(cards[ref] == 'GAME_005' for ref in context['offers']):
                    raise ValueError(f'Coin in opening hand candidates: {rid}')
        dest = original
        if not use_verified:
            dest = output / 'cleaned' / rid / 'samples.jsonl'
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows).encode('utf-8')
            dest.write_bytes(data)
        games.append({'replay_id': rid, 'match_key': source['matchKey'], 'recorder_key': source['recorderKey'],
                      'source_sha256': source['sha256'], 'samples_sha256': hashlib.sha256(data).hexdigest(),
                      'samples_path': str(dest.resolve()), 'known_deck': [{'id': cid, 'count': deck[cid]} for cid in sorted(deck)],
                      'acquisition_batch': row.get('acquisition_batch'),
                      'rows': rows})
    unique = {(g['match_key'], g['recorder_key']) for g in games}
    if len(unique) != len(games) or len({g['source_sha256'] for g in games}) != len(games):
        raise ValueError('Duplicate match perspective or source')
    if verify_summary and (len(games) != family['views'] or len({match for match, _ in unique}) != family['matches']):
        raise ValueError('Selected cohort disagrees with the public composition report')
    audit = Counter(r['status'] for r in audits)
    if sum(audit.values()) != raw_hands:
        raise ValueError('Every opening hand must have a cleaning outcome')
    write_json(output / 'cleaning-report.json', {
        'games': len(games), 'raw_mulligans': raw_hands, 'without_mulligan': len(games) - raw_hands,
        'status': dict(audit), 'removed_fixed_cards': dict(Counter(
            f['reason'] for r in audits for f in r.get('evidence', {}).get('fixed_entities', []))),
        'issues': dict(Counter(i for r in audits for i in r['issues'])), 'decisions': audits,
    })
    return {'class_name': card_class, 'fingerprint': anchor_id, 'cards': family['representative_cards'],
            'games': games, 'overlap_threshold': 0.8,
            'raw_samples': sum(len(g['rows']) for g in games),
            'grouping': '>=80% main-deck multiset overlap to the fixed representative'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--index', type=Path, required=True)
    parser.add_argument('--composition', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=1121)
    parser.add_argument('--epochs', type=int, default=8)
    parser.add_argument('--batch-size', type=int, default=48)
    parser.add_argument('--class', dest='card_class', default='shaman')
    parser.add_argument('--anchor', default=ANCHOR)
    parser.add_argument('--allow-expanded-corpus', action='store_true',
                        help='Keep the report anchor while allowing newly acquired games')
    parser.add_argument('--width', type=int, default=128, choices=[64, 128])
    parser.add_argument('--layers', type=int, default=2, choices=[1, 2])
    parser.add_argument('--threads', type=int, default=6)
    parser.add_argument('--use-verified-mulligans', action='store_true')
    parser.add_argument('--previous-split', type=Path)
    args = parser.parse_args()
    args.device = 'cpu'
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(args.threads)
    previous = read(args.previous_split)['splits'] if args.previous_split else None
    reserved_sources = {}
    if previous:
        for split in previous.values():
            for game in split['sources']:
                reserved_sources.setdefault(game['match_key'], set()).add(game['replay_id'])
    group = build_group(args.index, args.composition, args.output, args.card_class, args.anchor,
                        verify_summary=not args.allow_expanded_corpus, use_verified=args.use_verified_mulligans,
                        reserved_sources=reserved_sources)
    partitions = None
    if previous:
        partitions = {name: sorted({g['match_key'] for g in split['sources']}) for name, split in previous.items()}
        partitions['train'] += sorted({g['match_key'] for g in group['games']} - reserved_sources.keys())
    raw, manifest = prepare(group, args.seed, fixed_partitions=partitions)
    if previous:
        for split in ('validation', 'test'):
            earlier = {(g['replay_id'], g['samples_sha256']) for g in previous[split]['sources']}
            current = {(g['replay_id'], g['samples_sha256']) for g in manifest['splits'][split]['sources']}
            if current != earlier or len(raw[split]) != previous[split]['usable_decisions']:
                raise ValueError(f'Frozen {split} set changed')
    identities = {name: {g['match_key'] for g in split['sources']} for name, split in manifest['splits'].items()}
    if sum(map(len, identities.values())) != len(set().union(*identities.values())):
        raise ValueError('Match leakage across splits')
    counts = {name: Counter(r['input']['context']['phase'] for r in split) for name, split in raw.items()}
    if any(not phases['mulligan'] for phases in counts.values()):
        raise ValueError('Every split needs verified opening hands')
    write_json(args.output / 'dataset.json', {
        'index': str(args.index.resolve()), 'composition': str(args.composition.resolve()),
        'matches_by_split': {name: len(keys) for name, keys in identities.items()},
        'matches_by_acquisition': {str(batch): len({g['match_key'] for g in group['games']
            if g['acquisition_batch'] == batch}) for batch in {g['acquisition_batch'] for g in group['games']}},
        'phases_by_split': counts,
    })
    train_one(group, args, prepared=(raw, manifest))


if __name__ == '__main__':
    main()
