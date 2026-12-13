"""Audit five independently frozen local replay batches."""
import argparse
from collections import Counter
from pathlib import Path

from audit_batch_3702 import run, select
from recompile_3702 import read, write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prior', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--frozen-manifest', type=Path)
    parser.add_argument('--include-first', action='store_true')
    parser.add_argument('--bridge', required=True, type=Path)
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--retry-errors', action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    frozen = args.frozen_manifest or args.output/'suite-manifest.json'
    if not frozen.exists():
        prior = read(args.prior)
        extra = select(600, prior=prior)
        if len(extra) < 400:
            raise ValueError(f'Need at least 400 additional distinct matches, found {len(extra)}')
        size, remainder = divmod(len(extra), 4)
        batches, cursor = {}, 0
        for index in range(2, 6):
            length = size + (index - 2 < remainder)
            batches[f'audit-{index:03d}'] = extra[cursor:cursor+length]
            cursor += length
        print({name:dict(Counter(row['family'] for row in rows)) for name, rows in batches.items()}, flush=True)
        write(frozen, batches)
    batches = read(frozen)
    if args.include_first:
        batches = {'audit-001':read(args.prior), **batches}
    for name, rows in batches.items():
        path = args.output/name
        if (path/'first-blockers.json').exists() and not (path/'errors.jsonl').exists():
            continue
        if path.exists() and not (path/'audit-version.json').exists():
            series = 2
            while (args.output/f'{name}-retry{series}').exists():
                previous = args.output/f'{name}-retry{series}'
                if (previous/'audit-version.json').exists() or (
                    (previous/'first-blockers.json').exists() and not (previous/'errors.jsonl').exists()
                ):
                    break
                series += 1
            path = args.output/f'{name}-retry{series}'
            if (path/'first-blockers.json').exists() and not (path/'errors.jsonl').exists():
                continue
        run(rows, args.bridge, path, args.workers, retry_errors=args.retry_errors)
        if (path/'recount-observable.json').exists():
            metric = read(path/'recount-observable.json')['metrics']['new_coverage_excluding_confirmed_missing_replay_evidence']
            print(name, metric, flush=True)
        else:
            print(name, read(path/'ledger.json')['summary'], flush=True)


if __name__ == '__main__':
    main()
