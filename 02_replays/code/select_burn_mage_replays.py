"""Select local burn Mage replay exports for the existing deck-family trainer."""
import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SIGNATURE = {'CATA_458', 'CATA_452', 'TIME_855'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('indexes', nargs='+', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    entries = {}
    for path in args.indexes:
        for row in json.loads(path.read_text('utf-8'))['replays']:
            if row.get('class_name') != 'mage' or row.get('training_scope') != 'standard':
                continue
            replay_id = row['replay_id']
            samples = (path.resolve().parent / replay_id / 'samples.jsonl')
            if not samples.is_file():
                samples = Path(row.get('samples_path') or '')
            if not samples.is_file():
                continue
            summary = ROOT / 'local' / 'replay-batch' / replay_id / 'summary.json'
            deck = json.loads(summary.read_text('utf-8'))['recordedDeck']
            if sum(card['count'] for card in deck) == 30 and SIGNATURE <= {card['cardId'] for card in deck}:
                entries.setdefault(replay_id, dict(row, samples_path=str(samples.resolve())))
    if not entries:
        parser.error('No exported standard burn Mage replays found')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({'replays': list(entries.values())}, indent=2) + '\n', 'utf-8')
    print(f'{len(entries)} replay views, {sum(row["samples"] for row in entries.values())} exported decisions')


if __name__ == '__main__':
    main()
