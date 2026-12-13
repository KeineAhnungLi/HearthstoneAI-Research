"""Compare paired action receipts offline. Writes one JSON report to stdout."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import re


def receipts(folder, model):
    found = {}
    for path in sorted(folder.glob(f'{model}-*.json')):
        record = json.loads(path.read_text(encoding='utf-8-sig'))
        if record.get('model') != model:
            continue
        key = (record['opponent'], record['seed'], record['seat'])
        if key in found or key[2] not in (0, 1) or record['outcome'] not in ('WON', 'LOST', 'TIED'):
            raise ValueError(f'Invalid or duplicate match receipt: {path}')
        trace = folder / record['trace'] if record.get('trace') else path.with_suffix('.jsonl')
        if not trace.exists() and trace.suffix == '.jsonl':
            trace = trace.with_suffix('.jsonl.gz')
        found[key] = (record, trace)
    return found


def read_trace(path, record):
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8-sig') as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    if not rows or len(rows) != record.get('steps', len(rows)):
        raise ValueError(f'Empty or truncated trace: {path}')
    for step, row in enumerate(rows):
        required = ('step', 'seed', 'model', 'turn', 'candidates', 'action', 'engine_action', 'heroes_after',
                    'decision_source', 'revision', 'resolution')
        if any(k not in row for k in required) or row['seed'] != record['seed'] or row['step'] != step:
            raise ValueError(f'Incomplete or misaligned trace: {path}, step={step}')
    return rows


def hp_view(heroes, seat):
    if heroes is None:
        return None
    return {'model': heroes[seat], 'opponent': heroes[1-seat]}


def observed(row, seat):
    # "policy" alone does not establish that the guard accepted the policy's first choice.
    return {'executed': row['engine_action'], 'model_preferred': row.get('model_preferred'),
            'decision_source': row['decision_source'], 'overridden': row.get('overridden'),
            'tool_evidence': row.get('tool_evidence'), 'heroes_after': hp_view(row['heroes_after'], seat)}


def compare(left, right):
    left_record, left_path = left
    right_record, right_path = right
    a, b = read_trace(left_path, left_record), read_trace(right_path, right_record)
    seat = left_record['seat']
    info = dict(opponent=left_record['opponent'], seed=left_record['seed'], model_seat=seat,
                left_result=left_record['outcome'], right_result=right_record['outcome'],
                left_trace=str(left_path), right_trace=str(right_path))
    prefix_certified = True
    for i, (x, y) in enumerate(zip(a, b)):
        if any(x[k] != y[k] for k in ('turn', 'model', 'revision', 'resolution', 'candidates')):
            return dict(info, status='decision_metadata_diverged', step=i)
        hx, hy = x.get('input_sha256'), y.get('input_sha256')
        if any(h is not None and not re.fullmatch('[0-9a-f]{64}', h) for h in (hx, hy)):
            raise ValueError(f'Malformed input digest at step {i}: {left_path}, {right_path}')
        if hx and hy and hx != hy:
            return dict(info, status='public_input_or_ordered_actions_diverged', step=i)
        prefix_certified = prefix_certified and bool(hx and hy)
        prior = a[i-1]['heroes_after'] if i else None
        before_left, before_right = x.get('heroes_before', prior), y.get('heroes_before', prior)
        if before_left is not None and before_right is not None and before_left != before_right:
            return dict(info, status='heroes_before_diverged', step=i)
        if x['action'] != y['action'] or x['engine_action'] != y['engine_action']:
            return dict(info, status='verified_first_decision' if prefix_certified else 'observed_only',
                        step=i, same_executed_prefix=i, turn=x['turn'], actor='model' if x['model'] else 'opponent',
                        candidate_count=x['candidates'], input_sha256=hx if prefix_certified else None,
                        heroes_before=hp_view(before_left or before_right, seat),
                        left=observed(x, seat), right=observed(y, seat))
        if x['heroes_after'] != y['heroes_after']:
            return dict(info, status='same_action_different_health', step=i)
    return dict(info, status='trace_length_diverged' if len(a) != len(b) else
                ('same_verified_execution' if prefix_certified else 'same_observed_execution'),
                same_executed_prefix=min(len(a), len(b)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('left', help='Reference model name as recorded in match receipts')
    parser.add_argument('right', help='Compared model name as recorded in match receipts')
    parser.add_argument('--all', action='store_true', help='Include every paired match')
    args = parser.parse_args()
    left = receipts(args.folder, args.left)
    right = receipts(args.folder, args.right)
    shared = sorted(left.keys() & right.keys())
    if args.left == args.right or not shared:
        parser.error('Two distinct models with at least one matched opponent, seed and seat are required.')
    rows = [compare(left[k], right[k]) for k in shared]
    examples = {}
    for direction, pair in [('loss_to_win', ('LOST', 'WON')), ('win_to_loss', ('WON', 'LOST'))]:
        flips = [r for r in rows if (r['left_result'], r['right_result']) == pair]
        # Select deterministically. Prefer an authenticated test-model decision, then its opponent.
        quality = {'verified_first_decision': 0, 'observed_only': 1}
        flips.sort(key=lambda r: (quality.get(r['status'], 2), r.get('actor') != 'model',
                                  r['opponent'], r['seed'], r['model_seat']))
        examples[direction] = {'count': len(flips), 'representative': flips[0] if flips else None}
    report = dict(left=args.left, right=args.right, paired=len(shared),
                  only_left=len(left.keys()-right.keys()), only_right=len(right.keys()-left.keys()),
                  statuses=Counter(r['status'] for r in rows), flips=examples,
                  interpretation='verified requires identical earlier executed actions and audit digests through the differing hand. '
                  'The digest covers the public decision context and ordered legal actions. observed_only identifies the '
                  'first logged action difference without certifying equal inputs. A later win or loss is descriptive. '
                  'A null override or preferred action was not recorded. Selected and target numbers are engine entity IDs.')
    if args.all:
        report['games'] = rows
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
