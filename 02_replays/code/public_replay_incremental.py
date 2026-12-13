"""Collect newly available public games, keeping each client build isolated."""
import argparse
from collections import Counter
from copy import copy
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import time

from public_replay_import import ingest, write
from public_replay_month import BEIJING, collect
from ranked_replay_sources import public_listings, replay_key
from support_directory import SupportDirectory

LOCAL = Path(__file__).resolve().parent / 'local'
DEFAULT = LOCAL / 'four-lanes-1202/ingest'
RETRY = {'network_error', 'http_429', 'browser_verification_required', 'worker_error'}
LIMIT = {'http_429', 'browser_verification_required'}
SEEK_DH_CARDS = {'BE_013', 'JAIL_719'}


def read(path):
    return json.loads(path.read_text('utf-8-sig'))


def observational_catalog(output, support):
    """Add the documented 37.2 event card to this batch's observation catalog."""
    evidence = output/'build-258741-db132533-zhCN.json'
    if not evidence.is_file():
        return {}
    payload = read(evidence)
    card = payload['card']
    if (card['id'], card['dbfId'], card['collectible']) != ('BE_EVENT_107', 132533, True):
        raise ValueError('invalid evidence for 37.2 Remnant of the Empire')
    version = copy(support)
    version.cards = dict(support.cards)
    version.cards[card['id']] = card | {
        'standardPool': True, 'standardLegal': True, 'bannedInStandard': False,
        'classes': [card['cardClass']], 'tags': {tag: 1 for tag in card['mechanics']},
    }
    return {'258741': version}


def source_index(output):
    hashes, matches, ids, providers, protected = set(), set(), set(), set(), set()
    prior_manifests = [p for p in DEFAULT.rglob('new-replays.json') if p.parent != output]
    for path in prior_manifests:
        for row in read(path)['replays']:
            hashes.add(row.get('source_sha256'))
            matches.add(row.get('match_key'))
            ids.add(row.get('replay_id'))
            providers.add((row.get('provider'), row.get('external_id')))
    for path in (LOCAL / 'replay-batch').glob('*/summary.json'):
        item = read(path)
        source = item.get('source') or {}
        ids.add(path.parent.name)
        hashes.add(item.get('sourceSha256') or source.get('sha256'))
        matches.add(source.get('matchKey'))
        providers.add((source.get('provider'), source.get('externalId')))
    for root in LOCAL.iterdir():
        if not root.is_dir() or root.name.startswith('four-lanes'):
            continue
        for name in ('frozen-split.json', 'frozen-evaluation.json', 'split.json'):
            path = root / name
            if not path.is_file():
                continue
            pending = [read(path)]
            while pending:
                item = pending.pop()
                if isinstance(item, list):
                    pending.extend(item)
                elif isinstance(item, dict):
                    if item.get('split') in ('validation', 'val', 'test', 'holdout'):
                        protected.update(item.get(k) for k in ('match_key', 'matchKey', 'source_sha256', 'replay_id'))
                    pending.extend(item.values())
    audit_holdout = DEFAULT.parent/'audit'/'frozen-manifest.json'
    if audit_holdout.is_file():
        for row in read(audit_holdout):
            protected.update(row.get(k) for k in ('match_key', 'source_sha256', 'replay_id'))
    return hashes - {None}, matches - {None}, ids, providers, protected - {None}


def run(output, upper, cap, listing_only=False, watch_seconds=0):
    lower = upper - timedelta(days=30)
    hashes, matches, ids, providers, protected = source_index(output)
    extras = [output]
    completed = set()
    historical_roots = [*LOCAL.glob('public-replays*'), LOCAL/'burn-mage-v2']
    for root in historical_roots if not listing_only else []:
        for path in root.rglob('*index.json'):
            if path.name not in ('month-index.json', 'download-index.json'):
                continue
            for item in read(path).get('replays', []):
                if item.get('status') == 'downloaded':
                    completed.add(replay_key(item))
    def priority(row):
        deck = row.get('deck', '').lower()
        if "c'thun" in deck and ('dh' in deck or 'demon hunter' in deck):
            return 0
        return 1 if 'dh' in deck or 'demon hunter' in deck else 2
    def plan():
        if listing_only:
            rows = {replay_key(r): r for r in read(output/'public-links.json')['replays'] if replay_key(r)}
        else:
            rows, _ = public_listings(extras)
        selected = [dict(row) for key, row in rows.items()
                    if key not in completed and key not in providers
                    and row.get('mode', 'Ranked Standard') == 'Ranked Standard']
        selected.sort(key=lambda row: row.get('discovered_at') or '', reverse=True)
        selected.sort(key=priority)
        return selected

    planned = plan()
    write(output/'pending.json', {'replays': planned})
    ledger = output/'results.json'
    previous = read(ledger) if ledger.exists() else {}
    if previous and previous['cutoff_beijing'] != upper.isoformat():
        raise ValueError('resume requires original cutoff')
    audited = {r['url']: r for r in previous.get('replays', [])}
    support = SupportDirectory()
    catalogs = observational_catalog(output, support)
    halted = set()

    def checkpoint():
        results = list(audited.values())
        accepted = [row for row in results if row['status'] == 'exported']
        write(output/'new-replays.json', {'replays': accepted})
        write(ledger, dict(cutoff_beijing=upper.isoformat(), start_beijing=lower.isoformat(),
                           historical_hashes=len(hashes), historical_match_keys=len(matches),
                           historical_ids=len(ids), holdout_identities=len(protected),
                           scheduled=len(planned), halted_providers=sorted(halted),
                           counts=dict(Counter(row['status'] for row in results)),
                           net_new_matches=len(accepted),
                           demon_hunter=sum(r.get('class_name') == 'demonhunter' for r in accepted),
                           seek_dh_listing_label=sum(r.get('seek_dh_listing_label', False) for r in accepted),
                           seek_dh_confirmed=sum(r.get('seek_dh_confirmed', False) for r in accepted),
                           engine_compatibility_verified=sum(bool(r.get('engine_candidates_verified')) for r in accepted),
                           replays=results))
    checkpoint()
    def feed():
        yield from planned
        if not listing_only or watch_seconds <= 0:
            return
        known = {entry['url'] for entry in planned}
        deadline = time.monotonic() + watch_seconds
        while time.monotonic() < deadline:
            try:
                added = [row for row in plan() if row['url'] not in known]
            except json.JSONDecodeError:
                added = []  # The browser inbox may be writing its next page.
            if not added:
                time.sleep(3)
                continue
            planned.extend(added)
            known.update(r['url'] for r in added)
            write(output/'pending.json', {'replays': planned})
            checkpoint()
            yield from added

    for entry in feed():
        url = entry['url']
        provider, external = replay_key(entry)
        if provider in halted:
            continue
        earlier = audited.get(url, {})
        retry_class = earlier.get('status') == 'quarantined' and earlier.get('reason', '').startswith('recorder_class_unknown:')
        retry_catalog = (earlier.get('build') in catalogs and not earlier.get('observational_card_catalog')
                         and earlier.get('reason') == 'complete_supported_size_deck_unavailable')
        retry_zip = earlier.get('status') == 'invalid_zip' and earlier.get('zip_attempts', 1) < 2
        missing_output = earlier.get('status') == 'exported' and any(
            not Path(earlier.get(key) or '').is_file() for key in ('artifact_path', 'samples_path'))
        if earlier and earlier['status'] not in RETRY and not retry_class and not retry_catalog and not retry_zip and not missing_output:
            continue
        if cap == 0:
            break
        cap -= 1
        job = output/'downloads'/provider/external
        prefetched = output/'prefetch'/provider/external
        if (prefetched/'download-index.json').is_file():
            job = prefetched
        manifest = job/'input.json'
        write(manifest, {'replays': [entry]})
        try:
            report = collect(manifest, job, lower.replace(tzinfo=None).isoformat(),
                             upper.replace(tzinfo=None).isoformat(), delay=0.35)
            row = report['replays'][0]
            if row['status'] == 'invalid_zip':
                row['zip_attempts'] = earlier.get('zip_attempts', 1 if retry_zip else 0) + 1
            if row['status'] in LIMIT:
                halted.add(provider)
            if row['status'] == 'downloaded':
                download = row['download']
                build = download.get('build') or download.get('metadata', {}).get('buildNumber')
                def reject(src, rid):
                    identities = {src['sha256'], src['matchKey'], rid}
                    if identities & protected:
                        return 'frozen_holdout'
                    if src['sha256'] in hashes or src['matchKey'] in matches or rid in ids:
                        return 'historical_duplicate'
                    if not src['matchKey']:
                        return 'unverified_match_identity'
                    if any(src['matchKey'] == r.get('match_key') or src['sha256'] == r.get('source_sha256')
                           for r in audited.values() if r['status'] == 'exported' and r['url'] != url):
                        return 'new_batch_duplicate'
                    return None
                if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*', str(build)):
                    row['status'] = 'unknown_client_build'
                else:
                    patch_dir = output/'builds'/str(build)
                    imported = ingest(job/'download-index.json', patch_dir/'by-replay'/external,
                                      since=lower.date().isoformat(),
                                      until=(upper.date()+timedelta(days=1)).isoformat(),
                                      artifact_root=patch_dir, support=catalogs.get(str(build), support), reject_source=reject)[0]
                    row.update(imported, url=url, build=str(build),
                               artifact_path=str(patch_dir/'replays'/f"{imported.get('replay_id')}.ssr.json"),
                               seek_dh_listing_label="void c'thun dh" in entry.get('deck','').lower())
                    if str(build) in catalogs:
                        row['observational_card_catalog'] = '258741:BE_EVENT_107'
                    if imported['status'] == 'exported' and row['class_name'] == 'demonhunter':
                        summary = read(patch_dir/'replay-batch'/row['replay_id']/'summary.json')
                        deck_ids = {card['cardId'] for card in summary['recordedDeck']}
                        row['seek_dh_confirmed'] = SEEK_DH_CARDS <= deck_ids
                    if imported.get('reason') in ('frozen_holdout','historical_duplicate','new_batch_duplicate','unverified_match_identity'):
                        row['status'] = imported['reason']
        except (ValueError, KeyError, OSError, TypeError) as exc:
            row = dict(entry, status='worker_error', detail=type(exc).__name__)
        audited[url] = row
        checkpoint()
    return read(ledger)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT)
    parser.add_argument('--cutoff', required=True, help='Original timezone-aware cutoff for a resumable batch')
    parser.add_argument('--limit', default=120, type=int)
    parser.add_argument('--listing-only', action='store_true', help='Use the fresh public-links.json in the output folder')
    parser.add_argument('--watch-seconds', default=0, type=int, help='Continue accepting new listing pages after the initial queue')
    args = parser.parse_args()
    cutoff = datetime.fromisoformat(args.cutoff)
    if cutoff.tzinfo is None:
        parser.error('--cutoff requires timezone')
    result = run(args.output.resolve(), cutoff.astimezone(BEIJING), args.limit, args.listing_only, args.watch_seconds)
    print(json.dumps({k:v for k,v in result.items() if k != 'replays'}, ensure_ascii=False))
