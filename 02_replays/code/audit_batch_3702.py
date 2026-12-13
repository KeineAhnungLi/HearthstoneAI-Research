"""Freeze and compile a disjoint batch of local standard replay artifacts."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import os
import re

from recompile_3702 import FROZEN, LOCAL, process, read, write


def family_deck(artifact):
    return Counter({row['cardId']: row['count'] for row in artifact.get('recordedDeck', [])
                    if row.get('cardId') and isinstance(row.get('count'), int)})


def select(count, prior=()):
    frozen = read(FROZEN)
    excluded_ids, excluded_keys, excluded_hashes = set(), set(), set()
    decks, clients = {}, set()
    for family, model in frozen['models'].items():
        frequencies = Counter()
        for rows in model['partitions'].values():
            for r in rows:
                excluded_ids.add(r['replay_id'])
                excluded_keys.add(r['match_key'])
                excluded_hashes.add(r['source_sha256'])
        for r in model['partitions']['train']:
            artifact = read(LOCAL / 'replays' / f"{r['replay_id']}.ssr.json")
            clients.add(str(artifact['source'].get('clientVersion')))
            deck = family_deck(artifact)
            if sum(deck.values()) >= 30:
                frequencies[tuple(sorted(deck.items()))] += 1
        decks[family] = [Counter(dict(sig)) for sig, _ in frequencies.most_common(4)]
    for r in prior:
        excluded_ids.add(r['replay_id'])
        excluded_keys.add(r['match_key'])
        excluded_hashes.add(r['source_sha256'])
    candidates = []
    for path in sorted((LOCAL / 'replays').glob('*.ssr.json')):
        rid = path.name.removesuffix('.ssr.json')
        if rid in excluded_ids:
            continue
        with path.open(encoding='utf-8') as f:
            header = f.read(8192)
        try:
            src = json.JSONDecoder().raw_decode(header.split('"source":', 1)[1].lstrip())[0]
        except (ValueError, IndexError):
            continue
        match, sha = src.get('matchKey'), src.get('sha256')
        if (str(src.get('clientVersion')) not in clients or str(src.get('format')) != '2'
                or not src.get('playedAt') or not match or match in excluded_keys
                or not sha or sha in excluded_hashes):
            continue
        artifact = read(path)
        deck = family_deck(artifact)
        if sum(deck.values()) < 30:
            continue
        best = max(((sum((deck & reference).values()) / max(sum(deck.values()), sum(reference.values())), family)
                    for family, refs in decks.items() for reference in refs), default=(0, 'other'))
        candidates.append(dict(replay_id=rid, match_key=match, source_sha256=sha,
                               family=best[1] if best[0] >= .8 else 'other',
                               family_overlap=round(best[0], 4), played_at=src['playedAt'],
                               provider=src.get('provider'), client=src.get('clientVersion')))
    candidates.sort(key=lambda r: (r['family'] != 'other', r['played_at'], r['family_overlap'], r['replay_id']), reverse=True)
    selected, matches, sources = [], set(), set()
    for r in candidates:
        if r['match_key'] in matches or r['source_sha256'] in sources:
            continue
        selected.append(r)
        matches.add(r['match_key'])
        sources.add(r['source_sha256'])
        if len(selected) == count:
            break
    if len(selected) < 100:
        raise ValueError(f'Only {len(selected)} eligible disjoint local matches')
    return selected


def atomic_write(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    write(temporary, value)
    temporary.replace(path)


def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def audit_version(bridge):
    modules = ('audit_batch_3702', 'recompile_3702', 'backend', 'ai_contract',
               'clean_burn_mage_choices', 'lethal_replay', 'replay_cross_turn_check',
               'replay_amitut', 'replay_engine', 'replay_rule_history', 'replay_sequence_check', 'replay_training',
               'support_directory', 'rank_3702_first_blockers', 'recount_3702_observable')
    code = {name: file_hash(Path(__file__).with_name(name + '.py')) for name in modules}
    assemblies = {path.name: file_hash(path) for path in sorted(bridge.parent.iterdir())
                  if path.is_file() and path.suffix in ('.dll', '.json')}
    catalogs = (LOCAL.parent/'data/engine-catalog.json', LOCAL.parent.parent/'data/catalog.sqlite')
    data = {str(path.relative_to(LOCAL.parent.parent)): file_hash(path) for path in catalogs}
    return dict(bridge=str(bridge), code=code, assemblies=assemblies, data=data)


def validate_rows(rows):
    for key in ('replay_id', 'match_key', 'source_sha256'):
        values = [row[key] for row in rows]
        if any(not isinstance(value, str) or not value for value in values) or len(set(values)) != len(values):
            raise ValueError(f'Invalid or duplicate manifest {key}')
    for row in rows:
        rid = row['replay_id']
        if not re.fullmatch(r'[a-zA-Z0-9_-]+', rid):
            raise ValueError(f'Invalid replay identifier: {rid!r}')
        if 'artifact_match_key' in row and row['artifact_match_key'] != row['match_key']:
            if row['artifact_match_key'] is not None:
                raise ValueError(f'A recorded match key cannot be replaced: {rid}')
            if (row['match_key'] != 'unresolved-' + rid and
                    not (re.fullmatch(r'[0-9a-f]{64}', row['match_key']) and row.get('match_key_evidence'))):
                raise ValueError(f'Missing evidence for recovered match key: {rid}')
        actions = row.get('root_actions')
        if actions is not None and (type(actions) is not int or actions < 0):
            raise ValueError(f'Invalid frozen action count: {rid}')


def extract_issues(report):
    steps = report['steps']
    differences = []
    for step in steps:
        if (step.get('differences') or step.get('attachment_differences')
                or step.get('candidate_status') == 'difference'
                or step['status'] in ('before_difference', 'after_difference', 'action_unmatched',
                                      'execution_error')):
            differences.append(step)
    stops = []
    completed = {'checked', 'random_cut', 'choice_cut', 'opponent_reveal_cut', 'evidence_limited_cut',
                 'amber_out_of_scope_cut', 'elise_evidence_cut', 'spawn_evidence_cut',
                 'informant_evidence_cut', 'verified_prepare_cut'}
    for index, segment in enumerate(report['segments']):
        low, high = segment['start'], segment['end']
        within = [step for step in steps if (
            step['segment_index'] == index if 'segment_index' in step else low < step['event'] <= high)]
        reason = segment['status']
        skipped = segment['total_actions'] - len(within)
        if reason in completed and not skipped:
            continue
        step = next((step for step in reversed(within) if step['status'] == reason), {})
        stops.append(dict(event=step.get('event', low), status=reason, skipped_actions=skipped,
                          limitations=segment.get('limitations', []), error=step.get('error', segment.get('error')),
                          evidence=step, segment_index=index))
    return dict(differences=differences, first_blocker=min(stops, key=lambda stop: stop['event'], default=None),
                stops=stops)


def audit_entry(row, report, result_path, artifact_hash=None, diagnostic=False):
    if report['sha256'] != row['source_sha256'] or report['replay_id'] != row['replay_id']:
        raise ValueError('Alignment source identity drift')
    actual = report.get('actions')
    expected = row.get('root_actions')
    if expected is not None and actual is not None and expected != actual:
        raise ValueError(f'Action denominator changed: {expected} -> {actual}')
    entry = dict(row, status='diagnosed' if diagnostic else 'scanned',
                 artifact_sha256=artifact_hash, result_path=str(result_path),
                 result_sha256=file_hash(result_path))
    if not diagnostic:
        entry.update(root_actions=actual, reached_actions=len(report['steps']),
                     aligned_actions=sum(step['status'] == 'observed_state_equal' for step in report['steps']))
    return entry | extract_issues(report)


def summary(entries, diagnostic=False):
    states = Counter(entry['status'] for entry in entries)
    result = dict(frozen_games=len(entries), status_counts=dict(states),
                  issues=sum(len(entry.get('differences', [])) for entry in entries),
                  games_with_a_blocker=sum(bool(entry.get('first_blocker')) for entry in entries))
    if not diagnostic:
        unknown = sum(entry.get('root_actions') is None for entry in entries)
        actions = sum(entry.get('root_actions') or 0 for entry in entries)
        aligned = sum(entry.get('aligned_actions', 0) for entry in entries)
        result.update(fixed_action_denominator=actions if not unknown else None,
                      known_root_actions=actions, games_missing_root_action_count=unknown,
                      aligned_actions=aligned,
                      aligned_percent=100*aligned/actions if actions and not unknown else None)
    return result


def frozen_ledger(source, output):
    output.mkdir(parents=True, exist_ok=True)
    rows, entries, batches = [], [], {}
    for path in sorted(source.glob('audit-*/batch-manifest.json')):
        batch = path.parent.name
        start = len(entries)
        for row in read(path):
            rid = row['replay_id']
            alignment = path.parent/'replays'/rid/'alignment.json'
            try:
                report = read(alignment)
                entry = audit_entry(row, report, alignment)
            except (OSError, ValueError, KeyError) as error:
                entry = dict(row, status='error', error=str(error))
            if entry.get('root_actions') is not None:
                row = dict(row, root_actions=entry['root_actions'])
            rows.append(row)
            entries.append(entry | {'batch': batch})
        batches[batch] = summary(entries[start:])
    validate_rows(rows)
    atomic_write(output/'frozen-manifest.json', rows)
    atomic_write(output/'frozen-ledger.json', dict(source=str(source), source_version='archived alignments',
                                                  batches=batches, summary=summary(entries), replays=entries))
    return entries


def artifact_path(row):
    if row.get('artifact_path'):
        return Path(row['artifact_path'])
    return LOCAL/'replays'/f"{row['replay_id']}.ssr.json"


@lru_cache(maxsize=1)
def action_support():
    from recompile_3702 import SupportDirectory
    return SupportDirectory()


def source_identity(row, count_actions=False):
    path = artifact_path(row)
    artifact = read(path)
    source = artifact['source']
    if (source.get('sha256') != row['source_sha256']
            or source.get('matchKey') != row.get('artifact_match_key', row['match_key'])
            or row.get('client') is not None and str(source.get('clientVersion')) != str(row['client'])):
        raise ValueError('Replay artifact source identity drift')
    actions = row.get('root_actions')
    if count_actions and actions is None:
        from recompile_3702 import timeline
        indexes = [event['index'] for event in artifact['events']]
        actions = len(timeline(artifact, indexes[0], indexes[-1]+1, action_support())[0])
    return file_hash(path), actions


def scan_imports(source, bridge, output, workers, retry_errors=False):
    root = output/'ingest-batches'
    root.mkdir(parents=True, exist_ok=True)
    with writer_lock(root):
        scan_imports_locked(source, bridge, output, root, workers, retry_errors)


def scan_imports_locked(source, bridge, output, root, workers, retry_errors):
    incoming = read(source)['replays']
    frozen = read(output/'frozen-manifest.json')
    compatible = {str(row['client']) for row in frozen}
    existing = sorted(root.glob('*/batch-manifest.json'))
    prior = frozen + [row for path in existing for row in read(path)]
    keys = ('replay_id', 'match_key', 'source_sha256')
    seen = {key: {row[key] for row in prior} for key in keys}
    rows, excluded = [], []
    for entry in incoming:
        if entry.get('status') != 'exported' or not entry.get('artifact_path'):
            continue
        client = str(entry.get('build') or entry.get('client_version'))
        if client not in compatible:
            excluded.append(dict(replay_id=entry['replay_id'], client=client))
            continue
        if any(entry[key] in seen[key] for key in keys):
            continue
        row = {key: entry[key] for key in keys}
        row.update(client=client, family=entry.get('class_name') or 'other',
                   artifact_path=str(Path(entry['artifact_path']).resolve()),
                   played_at=entry.get('played_at'), provider=entry.get('provider'))
        rows.append(row)
        for key in keys:
            seen[key].add(row[key])
    atomic_write(root/'incompatible-builds.json', excluded)
    for path in existing:
        if not (path.parent/'ledger.json').exists() or (retry_errors and (path.parent/'errors.jsonl').exists()):
            run(read(path), bridge, path.parent, workers, retry_errors=retry_errors)
    if rows:
        fingerprint = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:16]
        run(rows, bridge, root/fingerprint, workers)
    print(dict(new_games=len(rows), incompatible_games=len(excluded)), flush=True)


def run(rows, bridge, output, workers=3, diagnostic_restarts=0, retry_errors=False):
    validate_rows(rows)
    bridge = bridge.resolve()
    if not bridge.is_file():
        raise FileNotFoundError(bridge)
    version = dict(audit_version(bridge), diagnostic_restarts=diagnostic_restarts)
    if diagnostic_restarts:
        output = output/'diagnostic'
    output.mkdir(parents=True, exist_ok=True)
    with writer_lock(output):
        return run_locked(rows, bridge, output, workers, diagnostic_restarts, retry_errors, version)


@contextmanager
def writer_lock(output):
    with (output/'writer.lock').open('a+b') as lock:
        # Windows byte locks are released automatically if a coordinator is interrupted.
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def run_locked(rows, bridge, output, workers, diagnostic_restarts, retry_errors, version):
    manifest_path = output/'batch-manifest.json'
    version_path = output/'audit-version.json'
    if manifest_path.exists() and read(manifest_path) != rows:
        raise ValueError('Frozen audit manifest changed. Use a separate output directory.')
    if version_path.exists():
        if read(version_path) != version:
            raise ValueError('Audit code, bridge, or mode changed. Use a separate output directory.')
    elif any((output/name).exists() for name in ('replays', 'discover.jsonl', 'errors.jsonl')):
        raise ValueError('Archived batch has no version receipt. Use --frozen-source or a separate output directory.')
    atomic_write(version_path, version)
    atomic_write(manifest_path, rows)
    state = output/'game-status'
    state.mkdir(exist_ok=True)
    entries, jobs = {}, []
    for row in rows:
        rid = row['replay_id']
        receipt = state/f'{rid}.json'
        old = read(receipt) if receipt.exists() else None
        if old and old['entry']['status'] == 'error' and not retry_errors:
            entries[rid] = old['entry']
            continue
        try:
            saved = old['entry'] if old else {}
            if saved.get('root_actions') is not None:
                row = dict(row, root_actions=saved['root_actions'])
            artifact_hash, actions = source_identity(row, count_actions=not old or old['entry']['status']=='error')
            if saved.get('artifact_sha256') and artifact_hash != saved['artifact_sha256']:
                raise ValueError('Saved audit artifact hash changed')
            if old and old['entry']['status'] != 'error':
                entry = old['entry']
                if (artifact_hash != entry['artifact_sha256']
                        or file_hash(Path(entry['result_path'])) != entry['result_sha256']):
                    raise ValueError('Saved replay artifact or alignment hash changed')
                entries[rid] = entry
                continue
            jobs.append((dict(row, root_actions=actions), artifact_hash))
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            entry = dict(row, status='error', error=str(error))
            for key in ('root_actions', 'artifact_sha256'):
                if saved.get(key) is not None:
                    entry[key] = saved[key]
            entries[rid] = entry
            atomic_write(receipt, dict(entry=entry, choices=[]))
    for row, _ in jobs:
        entries[row['replay_id']] = dict(row, status='pending')
    publish_progress(output, entries, diagnostic_restarts)
    print(dict(replays=len(rows), pending=len(jobs), workers=workers), flush=True)
    if jobs:
        result_name = 'diagnosis.json' if diagnostic_restarts else 'alignment.json'
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(process, (row['replay_id'], str(output.resolve()), str(bridge),
                                             True, False, diagnostic_restarts,
                                             str(artifact_path(row).resolve()))): (row, source_hash)
                       for row, source_hash in jobs}
            for future in as_completed(futures):
                row, artifact_hash = futures[future]
                rid = row['replay_id']
                try:
                    report, choices = future.result()
                    if source_identity(row)[0] != artifact_hash:
                        raise ValueError('Replay artifact changed during audit')
                    result_path = output.resolve()/'replays'/rid/result_name
                    entry = audit_entry(row, report, result_path, artifact_hash, bool(diagnostic_restarts))
                except Exception as error:
                    entry = dict(row, status='error', error=str(error), artifact_sha256=artifact_hash)
                    choices = []
                atomic_write(state/f'{rid}.json', dict(entry=entry, choices=choices))
                entries[rid] = entry
                publish_progress(output, entries, diagnostic_restarts)
                first = entry.get('first_blocker') or {}
                print(dict(replay_id=rid, status=entry['status'], event=first.get('event'),
                           error=entry.get('error')), flush=True)
    final_version = dict(audit_version(bridge), diagnostic_restarts=diagnostic_restarts)
    version_verified = final_version == version
    atomic_write(output/'audit-version-at-finish.json', final_version)
    atomic_write(output/'ledger.json', dict(summary=summary(entries.values(), diagnostic_restarts),
                                             version_verified=version_verified,
                                             replays=[entries[row['replay_id']] for row in rows]))
    if not version_verified:
        print('Audit dependencies changed while running. Inspect both version receipts.', flush=True)
    write_jsonl(output/'errors.jsonl', (entry for entry in entries.values() if entry['status'] == 'error'))
    if diagnostic_restarts:
        return
    write_jsonl(output/'discover.jsonl', (
        dict(sample, partition='audit', family=row['family'], match_key=row['match_key'])
        for row in rows if entries[row['replay_id']]['status'] == 'scanned'
        for sample in read(state/f"{row['replay_id']}.json")['choices']))
    if version_verified and all(entry['status'] == 'scanned' for entry in entries.values()):
        from recount_3702_observable import recount
        from rank_3702_first_blockers import diagnose
        atomic_write(output/'recount-observable.json', recount(output))
        try:
            atomic_write(output/'first-blockers.json', diagnose(output))
        except AssertionError as error:
            print(f'Legacy blocker accounting rejected a segment: {error}', flush=True)
    else:
        for name in ('recount-observable.json', 'first-blockers.json'):
            (output/name).unlink(missing_ok=True)


def publish_progress(output, entries, diagnostic):
    atomic_write(output/'progress.json', dict(summary=summary(entries.values(), diagnostic),
                 errors=[entry for entry in entries.values() if entry['status'] == 'error'],
                 pending=[rid for rid, entry in entries.items() if entry['status'] == 'pending']))


def write_jsonl(path, rows):
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False)+'\n')
    if temporary.stat().st_size:
        temporary.replace(path)
    else:
        temporary.unlink()
        path.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--bridge', type=Path)
    parser.add_argument('--count', type=int, choices=range(100, 201), default=150)
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--frozen-source', type=Path,
                        help='Report on an archived five-batch directory without running the engine')
    parser.add_argument('--ingest-manifest', type=Path,
                        help='Scan newly exported matches from compatible frozen client builds')
    parser.add_argument('--retry-errors', action='store_true')
    parser.add_argument('--diagnostic-restarts', type=int, choices=range(1, 21), default=0,
                        help='Resume after deterministic failures for diagnosis without scoring coverage')
    args = parser.parse_args()
    if args.frozen_source:
        frozen_ledger(args.frozen_source, args.output)
    else:
        if not args.bridge:
            parser.error('--bridge is required for scanning')
        if args.ingest_manifest:
            scan_imports(args.ingest_manifest, args.bridge, args.output, args.workers, args.retry_errors)
            raise SystemExit
        base = args.output/'diagnostic' if args.diagnostic_restarts else args.output
        saved = base/'batch-manifest.json'
        rows = read(args.manifest) if args.manifest else read(saved) if saved.exists() else select(args.count)
        run(rows, args.bridge, args.output, args.workers,
            args.diagnostic_restarts, args.retry_errors)

