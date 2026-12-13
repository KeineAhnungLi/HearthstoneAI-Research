"""Apply the legacy tactical cleaner to the recompiled, visible policy decisions."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import gzip
import json
from pathlib import Path

from backend import Bridge
from ranked_replay_clean import clean
from recompile_3702 import LOCAL, read, write
from replay_training import Observation


BRIDGE = None
ALIASES = {'HERO_10bp2': 'HERO_10bp', 'CS2_034_H1': 'CS2_034', 'CS2_017_HS1': 'CS2_017'}


def audit(job):
    game, alignment, dll = job
    rid = game['replay_id']
    artifact = read(LOCAL / 'replays' / f'{rid}.ssr.json')
    with gzip.open(alignment / 'replays' / rid / 'policy-decisions.json.gz', 'rt', encoding='utf-8') as stream:
        rows = json.load(stream)
    rows = [dict(input=row['input'], target=dict(action_index=row['action_index']),
                 meta=dict(observation_epoch=row['epoch'], turn=row['turn'],
                           decision_id=f"{rid}:{row['event']}", context_cutoff_event=row['cutoff']))
            for row in rows]
    obs = Observation(artifact)
    cuts = {row['meta']['context_cutoff_event'] for row in rows}
    checkpoints = {}
    if cuts:
        last = max(cuts)
        for event in artifact['events']:
            if event['index'] > last:
                break
            obs.apply(event)
            if obs.index in cuts:
                checkpoints[obs.index] = obs.checkpoint()
    global BRIDGE
    if BRIDGE is None or BRIDGE.process.poll() is not None:
        BRIDGE = Bridge(dll, timeout=45)
    result = clean(game, BRIDGE, ALIASES, 250, verified_rows=rows, checkpoints=checkpoints)
    return rid, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frozen', required=True, type=Path)
    parser.add_argument('--alignment', required=True, type=Path)
    parser.add_argument('--bridge', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--workers', type=int, default=4)
    args = parser.parse_args()
    games = {}
    for model in read(args.frozen)['models'].values():
        train = {entry['replay_id'] for entry in model['partitions']['train']}
        manifest = read(Path(model['original_manifest']))
        games.update({entry['replay_id']: entry for entry in manifest['splits']['train']['sources']
                      if entry['replay_id'] in train})
    jobs = [(game, args.alignment, args.bridge) for game in games.values()]
    with ProcessPoolExecutor(args.workers) as pool:
        result = {}
        for index, (rid, values) in enumerate(pool.map(audit, jobs), 1):
            result[rid] = values
            if index % 25 == 0 or index == len(jobs):
                print(f'Audited {index}/{len(jobs)} training replays', flush=True)
    write(args.output, result)


if __name__ == '__main__':
    main()
