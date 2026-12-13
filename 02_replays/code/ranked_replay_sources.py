"""Collect the archived public listings and recover their displayed rank labels."""
from collections import defaultdict
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import argparse
import json
import re

LOCAL = Path(__file__).resolve().parent / 'local'
ARCHETYPES = {'Burn Mage', "Void C'Thun DH", 'Blood DK', 'Harold Blood DK'}


def read(path):
    return json.loads(Path(path).read_text('utf-8'))


def replay_key(row):
    url = urlparse(row.get('url') or '')
    provider = row.get('provider')
    external = row.get('external_id') or row.get('externalId')
    if url.hostname == 'replays.firestoneapp.com':
        provider = 'firestone'
        external = external or parse_qs(url.query).get('reviewId', [None])[0]
    if url.hostname == 'hsreplay.net':
        provider = 'hsreplay'
        external = external or url.path.strip('/').split('/')[-1]
    return (provider, external) if provider and external else None


def public_listings(extra=()):
    roots = [*LOCAL.glob('public-replays*'), LOCAL/'burn-mage-v2', *extra]
    paths = {p for root in roots for pat in ('listing-pages.json', 'public-links.json')
             for p in root.rglob(pat)}
    rows = {}
    ranks = defaultdict(set)
    for path in sorted(paths):
        data = read(path)
        records = data['replays'] if isinstance(data, dict) else [row for page in data for row in page['rows']]
        for r in records:
            k = replay_key(r)
            if not k:
                continue
            if r.get('rank'):
                ranks[k].add(r['rank'])
            if k not in rows or r.get('rank'):
                rows[k] = r
    return rows, ranks


def tier(labels):
    label, = labels if len(labels) == 1 else ('',)
    if re.search(r'\blegend\b', label, re.I):
        place = re.search(r'\d+',label)
        return 'top1000' if place and int(place.group()) <= 1000 else 'legend'
    return 'other' if label else 'unknown'


def pending(extra=()):
    rows, ranks = public_listings(extra)
    already = set()
    bases = [*LOCAL.glob('public-replays*'), LOCAL/'burn-mage-v2']
    for base in bases:
        for p in [*base.glob('*index.json'), *base.glob('combined/*index.json'),
                  *base.glob('collection-1120/download/*index.json')]:
            for item in read(p).get('replays', []):
                if isinstance(item,dict) and item.get('status') in (
                    'downloaded','exported','not_ranked_standard','outside_date_window'):
                    already.add(replay_key(item))
    chosen = [r for k,r in rows.items() if k not in already and r.get('deck') in ARCHETYPES
              and r.get('mode','Ranked Standard')=='Ranked Standard']
    return sorted(chosen,key=lambda r: (('top1000','legend','other','unknown').index(
        tier(ranks[replay_key(r)])),r.get('discovered_at',''),r['url']))


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--output',type=Path,required=True)
    cli.add_argument('--listing',action='append',type=Path,default=[])
    cli.add_argument('--limit',type=int,default=200)
    args=cli.parse_args()
    rows=pending(args.listing)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps({'replays':rows[:args.limit]},ensure_ascii=False,indent=2),'utf-8')
    print('Pending public replay IDs:',len(rows),'scheduled:',min(len(rows),args.limit))
