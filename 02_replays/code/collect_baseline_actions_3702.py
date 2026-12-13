"""Collect fixed native roots from signed first scans without running the engine."""

import argparse
from contextlib import contextmanager
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'local/replay-repair-1203'
IDENTITY = ('event', 'pre', 'root_end', 'turn', 'player', 'source', 'target',
            'block', 'placement', 'branch', 'action')
FIRST_JOB = re.compile(r'base255790-(?:first-193|view([1-9]\d*)-(\d{2,}))-final\.json')
SHA = re.compile(r'[0-9a-f]{64}')
PROTECTION_KEYS = frozenset(('replay_id', 'match_key', 'source_sha256', 'provider_id'))


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def read_gzip(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def atomic_write(path, value):
    data = (json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf8')
    if path.suffix == '.gz':
        data = gzip.compress(data, compresslevel=5, mtime=0)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_bytes(data)
    tmp.replace(path)


@contextmanager
def one_collector(directory):
    # The OS releases this lock even if the terminal disconnects or the process dies.
    with (directory / '.collector.lock').open('a+b') as lock:
        lock.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def indexed(rows):
    by_id = {row['replay_id']: row for row in rows}
    require(len(rows) == len(by_id), 'duplicate replay ID')
    return by_id


def checked_manifest(path, protected):
    rows = indexed(read(path))
    for rid, row in rows.items():
        require(re.fullmatch(r'[0-9a-f]{32}', rid) and row['client'] == '255790'
                and SHA.fullmatch(row['source_sha256']), f'{rid}: invalid manifest identity')
        require(not any(row.get(key) in values for key, values in protected.items())
                and row.get('artifact_match_key') not in protected['match_key'],
                f'{rid}: protected alias in development manifest')
    return rows


def frozen_parser(base, version):
    frozen = base / 'releases/base255790'
    files = read(frozen / 'freeze.json')['files']
    src = frozen / 'hearthstone/solostone'
    expected = {**version['utilities'], 'replay_cross_turn_check.py': version['timeline_sha256']}
    require(all(files[f'hearthstone/solostone/{k}'] == v for k, v in expected.items()),
            'existing index and base255790 parser version disagree')
    parser_files = {k: v for k, v in files.items() if k.startswith('hearthstone/')}
    for name, h in parser_files.items():
        require(digest((frozen / name).read_bytes()) == h, f'{name}: frozen fingerprint mismatch')
    sys.path[:0] = [str(src), str(src.parent)]
    sys.dont_write_bytecode = True
    import replay_cross_turn_check
    import support_directory
    for module in (replay_cross_turn_check, support_directory):
        require(Path(module.__file__).resolve().parent == src.resolve(), 'imported an unfrozen parser')
    return replay_cross_turn_check.timeline, support_directory.SupportDirectory(), parser_files


def validate_index(row, manifest, receipt):
    rid = manifest['replay_id']
    roots = row['root_events']
    events = [r['event'] for r in roots]
    require(row['replay_id'] == rid and row['source_sha256'] == manifest['source_sha256']
            == receipt['source_sha256'] and row['artifact_sha256'] == receipt['artifact_sha256'],
            f'{rid}: root index input identity drift')
    require(type(receipt['actions']) is int and len(roots) == row['root_actions'] == receipt['actions']
            and events == sorted(set(events)), f'{rid}: root count or order differs')
    require(all(type(e) is int and row['first_raw_event'] <= e <= row['last_raw_event'] for e in events),
            f'{rid}: root outside recorded event range')
    require({s['event'] for s in receipt.get('steps', [])}.issubset(events),
            f'{rid}: old step missing from extracted native roots')
    return events


def roots_from_ssr(payload, manifest, receipt, packed_hash, timeline, support, previous=None):
    rid = manifest['replay_id']
    h = digest(payload)
    require(h == packed_hash == receipt['artifact_sha256'], f'{rid}: SSR hash differs from old receipt')
    artifact = json.loads(payload)
    require(artifact['replayId'] == rid and artifact['source']['sha256'] == manifest['source_sha256'],
            f'{rid}: SSR source identity differs from manifest')
    raw = {e['index']: e for e in artifact['events']}
    require(list(raw) == sorted(raw) and len(raw) == len(artifact['events']) and raw,
            f'{rid}: invalid native event sequence')
    first, last = next(iter(raw)), next(reversed(raw))
    if previous is None:
        actions, _, _ = timeline(artifact, first, last + 1, support)
        previous = dict(replay_id=rid, source_sha256=manifest['source_sha256'], artifact_sha256=h,
                        first_raw_event=first, last_raw_event=last, raw_event_count=len(raw),
                        root_actions=len(actions),
                        root_events=[{key: action[key] for key in IDENTITY if key in action} for action in actions])
    require((previous['first_raw_event'], previous['last_raw_event'], previous['raw_event_count'])
            == (first, last, len(raw)), f'{rid}: raw event span mismatch')
    validate_index(previous, manifest, receipt)
    for root in previous['root_events']:
        event = raw[root['event']]
        require(root['pre'] == root['event'] - 1, f'{rid}: incorrect native pre-cut')
        if root['action']['kind'] == 'end_turn':
            require((event['op'], event.get('tag'), event.get('value')) == ('tag_change', 19, 12),
                    f'{rid}: end-turn root is absent from native bytes')
        else:
            require((event['op'], event.get('source'), event.get('blockType')) ==
                    ('block_start', root['source'], root['block'])
                    and raw[root['root_end']]['op'] == 'block_end', f'{rid}: native root block mismatch')
    return previous


def collect_job(base, out, final_path, batch, protected, protection_hash, timeline, support, parser_files, page_size,
                used=None):
    job = final_path.name.removesuffix('-final.json')
    manifest_path = base / 'corpus/batches' / f'{batch}.json'
    if job == 'base255790-raw-extra-01' and batch == '255790-raw-extra-01':
        manifest_path = (base / '5080').resolve(strict=True).parent / 'corpus/raw-standard-supplement/manifest.json'
    rows = checked_manifest(manifest_path, protected)
    sources = {r['source_sha256'] for r in rows.values()}
    require(len(sources) == len(rows), f'{job}: duplicate source byte identity')
    if used is not None:
        require(not set(rows).intersection(used['id']) and not sources.intersection(used['source']),
                f'{job}: previously collected replay or source byte identity')
    final = read(final_path)
    require(final['completed'] and final['has_ledger'] and final['validation_errors'] == 0
            and not final['errors'] and not final['launch_errors']
            and final['expected'] == final['validated'] == len(rows)
            and final['progress']['status_counts'] == {'scanned': len(rows)}, f'{job}: not a signed first scan')
    receipt_path = final_path.with_name(f'{job}-steps.json.gz')
    receipts = read_gzip(receipt_path)
    require(receipts.keys() == rows.keys(), f'{job}: missing or unexpected old receipt')
    total = sum(r['actions'] for r in receipts.values())
    require(total == final['progress']['fixed_action_denominator'], f'{job}: signed denominator differs')
    output = out / f'{batch}.json.gz'
    provenance_path = out / f'{batch}.receipt.json'
    with ZipFile(final_path.with_name(f'{job}.zip')) as z:
        packed = z.read('batch.json')
        hashes = json.loads(z.read('hashes.json'))
        require(digest(packed) == hashes['batch.json'], f'{job}: packed manifest hash differs')
        require(all(hashes.get(n) == h for n, h in parser_files.items()), f'{job}: packed parser mismatch')
        if 'purpose.json' in z.namelist():
            purpose = json.loads(z.read('purpose.json'))
            require(purpose == {'purpose': 'first-scan', 'release': 'base255790',
                                'manifest_sha256': digest(manifest_path.read_bytes())},
                    f'{job}: archive lacks signed first-scan scope')
        else:
            require(job == 'base255790-first-193', f'{job}: missing first-scan purpose')
        packed_rows = indexed(json.loads(packed))
        require(packed_rows.keys() == rows.keys(), f'{job}: packed manifest membership differs')
        for rid, row in rows.items():
            member = f'inputs/{rid}.ssr.json'
            require(packed_rows[rid] == dict(row, artifact_path=member), f'{rid}: packed manifest row differs')
            receipt = receipts[rid]
            require(receipt['source_sha256'] == row['source_sha256']
                    and SHA.fullmatch(receipt['artifact_sha256']) and SHA.fullmatch(receipt['result_sha256'])
                    and hashes[member] == receipt['artifact_sha256'], f'{rid}: packed hash or receipt differs')
        provenance = dict(job=job, views=len(rows), root_actions=total,
                          manifest_sha256=digest(manifest_path.read_bytes()), packed_manifest_sha256=digest(packed),
                          completion_sha256=digest(final_path.read_bytes()),
                          steps_sha256=digest(receipt_path.read_bytes()),
                          protected_sha256=protection_hash,
                          parser_sha256=digest(json.dumps(parser_files, sort_keys=True).encode()))
        root_rows = []
        if output.is_file():
            existing = indexed(read_gzip(output))
            require(existing.keys() == rows.keys(), f'{job}: existing index membership differs')
            for rid, row in rows.items():
                if provenance_path.is_file():
                    validate_index(existing[rid], row, receipts[rid])
                else:
                    member = f'inputs/{rid}.ssr.json'
                    roots_from_ssr(z.read(member), row, receipts[rid], hashes[member], timeline, support,
                                   previous=existing[rid])
        else:
            pages = out / 'pages' / batch
            pages.mkdir(parents=True, exist_ok=True)
            ordered = list(rows)
            for start in range(0, len(ordered), page_size):
                ids = ordered[start:start + page_size]
                path = pages / f'{start:05d}-{start+len(ids):05d}.json.gz'
                if path.is_file():
                    saved = read_gzip(path)
                    data = saved['rows']
                    require(saved['receipt'] == provenance and [r['replay_id'] for r in data] == ids,
                            f'{job}: cached page input identity differs')
                    for row in data:
                        rid = row['replay_id']
                        validate_index(row, rows[rid], receipts[rid])
                else:
                    data = []
                    for rid in ids:
                        member = f'inputs/{rid}.ssr.json'
                        data.append(roots_from_ssr(z.read(member), rows[rid], receipts[rid], hashes[member],
                                                   timeline, support))
                    atomic_write(path, dict(receipt=provenance, rows=data))
                    print(f'{job} {start+len(ids)}/{len(rows)}', flush=True)
                root_rows.extend(data)
            atomic_write(output, root_rows)
    provenance['index_sha256'] = digest(output.read_bytes())
    if provenance_path.is_file():
        require(read(provenance_path) == provenance, f'{job}: signed root index changed')
    else:
        atomic_write(provenance_path, provenance)
    if used is not None:
        used['id'].update(rows)
        used['source'].update(sources)
    return provenance


def verify_previous(base, out, old, protected):
    batch = '255790-previous-view1-01'
    manifest_path = base / 'corpus/batches' / f'{batch}.json'
    roots_path = old / 'root-events-before.json'
    rows = checked_manifest(manifest_path, protected)
    roots = read(roots_path)
    output = out / f'{batch}.json.gz'
    existing = indexed(read_gzip(output))
    require(existing.keys() == rows.keys() == roots.keys() and len(rows) == 200, 'previous-200 membership differs')
    signed = dict(job='previous-200', views=len(rows), root_actions=0,
                  manifest_sha256=digest(manifest_path.read_bytes()),
                  prior_root_receipt_sha256=digest(roots_path.read_bytes()),
                  index_sha256=digest(output.read_bytes()))
    for rid, row in rows.items():
        old_roots = roots[rid]
        result = read(old / 'after/replays' / rid / 'alignment.json')
        receipt = dict(artifact_sha256=old_roots['artifact_sha256'], source_sha256=old_roots['source_sha256'],
                       actions=result['actions'], steps=result['steps'])
        require(digest(Path(row['artifact_path']).read_bytes()) == receipt['artifact_sha256'],
                f'{rid}: historical SSR differs from its signed hash')
        require(validate_index(existing[rid], row, receipt) == old_roots['events'], f'{rid}: prior old roots differ')
        signed['root_actions'] += receipt['actions']
    require(signed['root_actions'] == 13887, 'previous-200 signed denominator differs')
    provenance_path = out / f'{batch}.receipt.json'
    if provenance_path.is_file():
        require(read(provenance_path) == signed, 'previous-200 signed root index changed')
    else:
        atomic_write(provenance_path, signed)
    return signed


def write_collection(out, verified, pending, failed):
    summary = dict(batches=verified, pending=pending, failed=failed, views=sum(x['views'] for x in verified),
                   root_actions=sum(x['root_actions'] for x in verified))
    atomic_write(out / 'collection.json', summary)
    return summary


def signed_job_paths(directory):
    seen = set()
    while paths := sorted(set(directory.glob('base255790-*-final.json')) - seen):
        seen.update(paths)
        for path in paths:
            if match := FIRST_JOB.fullmatch(path.name):
                yield path, match
            elif path.name == 'base255790-raw-extra-01-final.json':
                yield path, None


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--base', type=Path, default=BASE)
    cli.add_argument('--previous', type=Path, default=ROOT / 'local/dh-parallel-next-1202')
    cli.add_argument('--page-size', type=int, default=16, choices=range(1, 33), metavar='1..32')
    args = cli.parse_args()
    base = args.base.resolve()
    out = base / 'corpus/baseline-actions'
    with one_collector(out):
        aliases = (base / 'corpus/protected-aliases.json').read_bytes()
        protected = {k: set(v) for k, v in json.loads(aliases).items()}
        require(protected.keys() == PROTECTION_KEYS, 'incomplete protection aliases')
        protection_hash = digest(aliases)
        timeline, support, parser_files = frozen_parser(base, read(out / 'version.json'))
        verified = [verify_previous(base, out, args.previous, protected)]
        previous = read(base / 'corpus/batches/255790-previous-view1-01.json')
        used = {'id': {r['replay_id'] for r in previous}, 'source': {r['source_sha256'] for r in previous}}
        pending = []
        failed = {}
        for path, match in signed_job_paths(base / '5080'):
            if match is None:
                batch = '255790-raw-extra-01'
            else:
                view, index = (int(match[1]), int(match[2])) if match[1] else (1, 1)
                batch = f'255790-new-view{view}-{index:02d}'
            job = path.name.removesuffix('-final.json')
            if not all(path.with_name(job + suffix).is_file() for suffix in ('.zip', '-steps.json.gz')):
                pending.append(job)
                continue
            try:
                result = collect_job(base, out, path, batch, protected, protection_hash, timeline, support,
                                     parser_files, args.page_size, used)
            except (BadZipFile, EOFError, KeyError, TypeError, ValueError) as exc:
                failed[job] = f'{type(exc).__name__}: {exc}'
                print(f'{job} withheld: {failed[job]}', flush=True)
                continue
            verified.append(result)
            print(f'{job} verified {verified[-1]["views"]} views / {verified[-1]["root_actions"]} roots', flush=True)
        require((base / 'corpus/protected-aliases.json').read_bytes() == aliases, 'protection changed during collection')
        summary = write_collection(out, verified, pending, failed)
        print(f'{len(verified)} batches / {summary["views"]} views / {summary["root_actions"]} roots'
              f'; pending={pending}; failed={list(failed)}')
        return bool(pending or failed)


if __name__ == '__main__':
    raise SystemExit(main())
