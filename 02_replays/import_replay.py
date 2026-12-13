"""Import one local replay into the observed-state and policy data contracts."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / 'code'), str(ROOT.parent / '03_models' / 'code')]

from replay_training import export
from support_directory import SupportDirectory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--demo', action='store_true')
    inputs.add_argument('--source', type=Path)
    parser.add_argument('--provider', choices=('hsreplay', 'firestone', 'hsbox'), default='hsreplay')
    parser.add_argument('--id', default='local-01', help='Export alias. HSBox needs a 32-hex alias.')
    parser.add_argument('--metadata', type=Path, help='Optional Firestone review metadata JSON')
    parser.add_argument('--catalog', type=Path, default=ROOT.parent / '01_engine/data/catalog.sqlite')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()

    support = SupportDirectory(catalog=args.catalog)
    if args.demo:
        from public_replay_import import convert
        artifact = convert(ROOT / 'samples/real-match.xml', 'hsreplay', 'release-demo-01',
                           support=support, artifact_root=args.output)
    elif args.provider == 'hsbox':
        from replay_import import convert
        report = convert(args.id, source_path=args.source, artifact_root=args.output, support=support)
        artifact = json.loads((args.output / 'replays' / (report['replayId'] + '.ssr.json')).read_text('utf-8'))
    else:
        from public_replay_import import convert
        metadata = json.loads(args.metadata.read_text('utf-8')) if args.metadata else None
        artifact = convert(args.source, args.provider, args.id, metadata,
                           support=support, artifact_root=args.output)

    replay_id = artifact['replayId']
    destination = args.output / 'decisions' / replay_id
    export(replay_id, destination, artifact=artifact)
    status = json.loads((destination / 'report.json').read_text('utf-8'))
    print(json.dumps({'replay_id': replay_id, 'events': len(artifact['events']),
                      'control_kinds': artifact['controlKinds'], 'export': status},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
