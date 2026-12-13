"""Build a new-game-only data index for the existing burn Mage family."""

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
BEIJING = timezone(timedelta(hours=8))


def read(path):
    return json.loads(path.read_text('utf-8'))


def summary(entry):
    return read(ROOT / 'local' / 'replay-batch' / entry['replay_id'] / 'summary.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--previous', required=True, type=Path)
    parser.add_argument('--new', required=True, type=Path)
    parser.add_argument('--anchor', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    anchor = Counter({card['cardId']: card['count'] for card in read(args.anchor)['cards']})
    by_match = set()
    hashes = set()
    for row in read(args.previous)['replays']:
        original = summary(row)
        by_match.add(original['source'].get('matchKey'))
        hashes.add(original['sourceSha256'])

    new_games = []
    excluded = Counter()
    entries = sorted(read(args.new)['replays'],
                     key=lambda row: (row.get('provider') != 'hsreplay', row['replay_id']))
    for row in entries:
        original = summary(row)
        match = original['source'].get('matchKey')
        digest = original['sourceSha256']
        deck = Counter({card['cardId']: card['count'] for card in original['recordedDeck']})
        overlap = sum((anchor & deck).values()) / max(sum(anchor.values()), sum(deck.values()))
        if row['class_name'] != 'mage' or row['training_scope'] != 'standard' or overlap < .8:
            excluded['outside_anchor_family'] += 1
        elif not match:
            excluded['missing_match_identity'] += 1
        elif match in by_match or digest in hashes:
            excluded['duplicate_match_or_source'] += 1
        elif not row.get('samples'):
            excluded['no_usable_decisions'] += 1
        else:
            by_match.add(match)
            hashes.add(digest)
            new_games.append(dict(row, match_key=match, overlap_to_anchor=overlap))

    dates = sorted(datetime.fromisoformat(row['played_at'].replace('Z', '+00:00'))
                   .astimezone(BEIJING).isoformat() for row in new_games)
    stats = {'exported_views': len(entries), 'new_matches': len(new_games),
             'samples': sum(row['samples'] for row in new_games),
             'mulligans': sum(row.get('mulligans', 0) for row in new_games),
             'first_beijing': dates[0] if dates else None, 'last_beijing': dates[-1] if dates else None,
             'excluded': dict(excluded)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({'replays': new_games, 'summary': stats}, indent=2) + '\n', 'utf-8')
    print(json.dumps(stats))


if __name__ == '__main__':
    main()
