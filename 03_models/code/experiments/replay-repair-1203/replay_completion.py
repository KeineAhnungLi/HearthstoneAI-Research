"""Validate a sealed replay audit, or resume only its missing and invalid games."""
import argparse
from datetime import datetime, timezone
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import shutil
import sys
import time
from tempfile import TemporaryDirectory
from zipfile import ZipFile

LOCAL_GAME_LIMIT = 8


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compromised(error):
    return isinstance(error, (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError))


class Audit:
    def __init__(self, runtime, manifest, output, seal, remote, seal_sha=None):
        self.runtime = runtime.resolve()
        self.manifest = manifest.resolve()
        self.output = output.resolve()
        self.bridge = self.runtime / 'bridge/Bridge.dll'
        self.code = self.runtime / 'hearthstone/solostone'
        if seal_sha:
            require(digest(seal) == seal_sha, 'Worker hash manifest differs from the archive')
        frozen = read(seal)
        frozen = frozen if remote else frozen['files']
        for name, expected in frozen.items():
            path = (self.runtime / name).resolve()
            require(path.is_relative_to(self.runtime), f'Invalid sealed path: {name}')
            require(digest(path) == expected, f'Sealed dependency differs: {name}')
        require('bridge/Bridge.dll' in frozen, 'Missing sealed bridge')
        if remote:
            require('batch.json' in frozen, 'Missing sealed batch manifest')
        sys.path[:0] = [str(self.code), str(self.code.parent)]
        import audit_batch_3702 as engine

        require(Path(engine.__file__).resolve() == self.code / 'audit_batch_3702.py',
                'Audit module does not belong to the selected runtime')
        self.engine = engine
        self.rows = read(self.manifest)
        require(bool(self.rows), 'Frozen manifest is empty')
        engine.validate_rows(self.rows)
        self.version = dict(engine.audit_version(self.bridge), diagnostic_restarts=0)
        version_files = {
            **{f'hearthstone/solostone/{name}.py': sha for name, sha in self.version['code'].items()},
            **{f'bridge/{name}': sha for name, sha in self.version['assemblies'].items()},
            **{('hearthstone/' + Path(name).as_posix()): sha for name, sha in self.version['data'].items()},
        }
        require(all(frozen.get(name) == sha for name, sha in version_files.items()),
                'Runtime fingerprint contains unexpected code, assemblies, or data')
        self.artifacts = {}
        for row in self.rows:
            rid = row['replay_id']
            path = engine.artifact_path(row)
            if remote:
                require(not path.is_absolute() and path.as_posix() in frozen,
                        f'{rid}: input is not sealed in the worker package')
            artifact = read(path)
            source = artifact['source']
            require(source.get('sha256') == row['source_sha256']
                    and source.get('matchKey') == row.get('artifact_match_key', row['match_key'])
                    and (row.get('client') is None or str(source.get('clientVersion')) == str(row['client'])),
                    f'{rid}: input identity differs')
            artifact_hash = digest(path)
            if remote:
                require(frozen[path.as_posix()] == artifact_hash, f'{rid}: input hash differs')
            if row.get('artifact_sha256') is not None:
                require(row['artifact_sha256'] == artifact_hash, f'{rid}: input hash differs')
            self.artifacts[rid] = artifact_hash, source.get('clientVersion')

    def version_matches(self, name):
        saved = read(self.output / name)
        bridge = Path(saved.pop('bridge')).resolve()
        expected = {key: value for key, value in self.version.items() if key != 'bridge'}
        return saved == expected and bridge == self.bridge

    def ensure_batch(self):
        require(read(self.output / 'batch-manifest.json') == self.rows, 'Frozen input manifest differs')
        require(self.version_matches('audit-version.json'), 'Initial audit fingerprint differs')

    def replay(self, row):
        rid = row['replay_id']
        receipt = read(self.output / 'game-status' / f'{rid}.json')
        entry = receipt['entry']
        choices = receipt['choices']
        require(isinstance(choices, list) and all(isinstance(choice, dict) for choice in choices),
                'Invalid choice receipt')
        require(entry['status'] == 'scanned' and 'error' not in entry, 'Game has no successful scan')
        artifact_hash, client = self.artifacts[rid]
        require(entry['artifact_sha256'] == artifact_hash, 'Input artifact hash differs')
        expected = self.output / 'replays' / rid / 'alignment.json'
        require(Path(entry['result_path']).resolve() == expected.resolve()
                and expected.resolve().is_relative_to(self.output), 'Unexpected alignment path')
        require(digest(expected) == entry['result_sha256'], 'Alignment hash differs')
        report = read(expected)
        require('error' not in report and str(report['version']) == str(client), 'Invalid alignment source')
        actions = report['actions']
        steps, segments, report_choices = (report[key] for key in ('steps', 'segments', 'choices'))
        require(type(actions) is int and actions >= 0 and all(
            isinstance(items, list) and all(isinstance(item, dict) for item in items)
            for items in (steps, segments, report_choices)) and len(steps) <= actions
            and (not actions or bool(segments)), 'Incomplete alignment')
        require(all('status' in step and 'event' in step for step in steps), 'Incomplete alignment step')
        rebuilt = self.engine.audit_entry(row, report, Path(entry['result_path']), artifact_hash)
        # The engine emits a string path exactly as passed. Path may normalize separators.
        rebuilt['result_path'] = entry['result_path']
        require(entry == rebuilt, 'Receipt differs from its input manifest or alignment')
        return entry, choices

    def foreign_outputs(self):
        expected = {row['replay_id'] for row in self.rows}
        receipts = (self.output/'game-status').glob('*.json')
        reports = (self.output/'replays').glob('*/alignment.json')
        return ([p for p in receipts if p.stem not in expected]
                + [p.parent for p in reports if p.parent.name not in expected])

    def inspect(self):
        errors = []
        entries = []
        discovery = []
        try:
            self.ensure_batch()
            require(self.version_matches('audit-version-at-finish.json'), 'Final audit fingerprint differs')
            foreign = self.foreign_outputs()
            require(not foreign, f'{len(foreign)} receipt or alignment paths are outside the frozen manifest')
        except Exception as error:
            if not compromised(error):
                raise
            errors.append(str(error))
        for row in self.rows:
            try:
                entry, choices = self.replay(row)
                entries.append(entry)
                discovery.extend(dict(sample, partition='audit', family=row['family'], match_key=row['match_key'])
                                 for sample in choices)
            except Exception as error:
                if not compromised(error):
                    raise
                errors.append(f"{row['replay_id']}: {error}")
        try:
            ledger = read(self.output / 'ledger.json')
            require(ledger['version_verified'] is True, 'Ledger runtime is unverified')
            require(ledger['replays'] == entries, 'Ledger differs from the complete per-game receipts')
            require(ledger['summary'] == self.engine.summary(entries), 'Ledger summary differs')
            require(self.engine.summary(entries)['status_counts'] == {'scanned': len(self.rows)},
                    'Some games have no successful scan')
            progress = read(self.output / 'progress.json')
            require(progress == dict(summary=ledger['summary'], errors=[], pending=[]), 'Progress is incomplete')
            error_log = self.output / 'errors.jsonl'
            require(not error_log.exists() or not error_log.read_text(encoding='utf-8-sig').strip(),
                    'A nonempty error log remains')
            discovered = self.output / 'discover.jsonl'
            actual = [json.loads(line) for line in discovered.read_text(encoding='utf-8-sig').splitlines()
                      if line.strip()] if discovered.exists() else []
            require(actual == discovery, 'Discovery output differs from the per-game receipts')
        except Exception as error:
            if not compromised(error):
                raise
            errors.append(str(error))
        return dict(completed=not errors, expected=len(self.rows), validated=len(entries), errors=errors)

    def resume(self, workers):
        self.output.mkdir(parents=True, exist_ok=True)
        with self.engine.writer_lock(self.output):
            verdict = self.inspect()
            if verdict['completed']:
                return verdict

            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
            archive = self.output / 'previous-attempts' / stamp

            def retain(path):
                if path.exists():
                    target = archive / path.relative_to(self.output)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if path.is_dir():
                        path.rename(target)
                    else:
                        shutil.move(path, target)

            try:
                self.ensure_batch()
                finish = self.output / 'audit-version-at-finish.json'
                if finish.exists():
                    try:
                        finished = read(finish)
                    except (OSError, ValueError):
                        finished = None
                    if isinstance(finished, dict) and set(finished) == set(self.version):
                        require(self.version_matches('audit-version-at-finish.json'),
                                'Runtime drift may affect every previously scanned replay')
            except Exception as error:
                if not compromised(error):
                    raise
                for name in ('audit-version.json', 'batch-manifest.json', 'game-status', 'replays'):
                    retain(self.output / name)

            for path in self.foreign_outputs():
                retain(path)
            for row in self.rows:
                rid = row['replay_id']
                try:
                    self.replay(row)
                except Exception as error:
                    if not compromised(error):
                        raise
                    retain(self.output / 'game-status' / f'{rid}.json')
                    retain(self.output / 'replays' / rid)
            for name in ('audit-version-at-finish.json', 'ledger.json', 'progress.json', 'errors.jsonl',
                         'discover.jsonl', 'recount-observable.json', 'first-blockers.json'):
                retain(self.output / name)
            if archive.exists():
                self.engine.atomic_write(archive / 'validation.json', verdict)
            # Engine compares the full version dictionary on resume. Refresh its location after a junction move.
            if (self.output / 'audit-version.json').exists():
                self.engine.atomic_write(self.output / 'audit-version.json', self.version)
            try:
                self.engine.run_locked(self.rows, self.bridge, self.output, workers, 0, True, self.version)
            except Exception:
                verdict = self.inspect()
                if not verdict['completed']:
                    raise
                # Auxiliary reports run after durable per-game and batch output is published.
                import traceback
                traceback.print_exc()
            self.version = dict(self.engine.audit_version(self.bridge), diagnostic_restarts=0)
            return self.inspect()


def install_archive(archive, runtime, expected):
    require(digest(archive) == expected, 'Transferred archive hash differs')
    with TemporaryDirectory(prefix='replay-install-', dir=runtime.parent) as temporary:
        staging = Path(temporary)
        with ZipFile(archive) as payload:
            names = payload.namelist()
            require(len(set(names)) == len(names), 'Duplicate archive entries')
            for name in names:
                path = (staging / name).resolve()
                require(path.is_relative_to(staging) and not Path(name).drive, f'Invalid archive path: {name}')
            sealed = json.loads(payload.read('hashes.json'))
            damaged = []
            for name, sha in sealed.items():
                target = runtime / name
                require(name in names and target.resolve().is_relative_to(runtime),
                        f'Invalid sealed archive member: {name}')
                if not target.is_file() or digest(target) != sha:
                    damaged.append(name)
            seal = runtime / 'hashes.json'
            expected_seal = sha256(payload.read('hashes.json')).hexdigest()
            if not seal.is_file() or digest(seal) != expected_seal:
                damaged.append('hashes.json')
            runtime.mkdir(exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
            saved = runtime / 'previous-payloads' / stamp
            for name in damaged:
                payload.extract(name, staging)
                target = runtime / name
                if target.exists():
                    backup = saved / name
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    target.rename(backup)
                target.parent.mkdir(parents=True, exist_ok=True)
                (staging / name).replace(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('inspect', 'resume'))
    parser.add_argument('--runtime', type=Path, default=Path('.'))
    parser.add_argument('--manifest', type=Path, default=Path('batch.json'))
    parser.add_argument('--output', type=Path, default=Path('results'))
    parser.add_argument('--seal', type=Path, default=Path('hashes.json'))
    parser.add_argument('--seal-sha')
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--archive-sha')
    parser.add_argument('--remote', action='store_true')
    parser.add_argument('--workers', type=int, default=3)
    args = parser.parse_args()
    try:
        if args.remote:
            runtime = args.runtime.resolve()
            if args.archive:
                install_archive(args.archive, runtime, args.archive_sha)
            if runtime.is_dir():
                os.chdir(runtime)
        audit = Audit(args.runtime if not args.remote else Path('.'), args.manifest, args.output,
                      args.seal, args.remote, args.seal_sha)
        if not args.remote and args.operation == 'resume':
            require(len(audit.rows) <= LOCAL_GAME_LIMIT, f'Local execution is limited to {LOCAL_GAME_LIMIT} selected games')
        if args.operation == 'inspect':
            result = audit.inspect()
        else:
            for attempt in range(4):
                try:
                    result = audit.resume(args.workers)
                    break
                except PermissionError as error:
                    # Windows readers can briefly disallow the progress-file rename.
                    # Reacquire the writer lock and reuse already validated receipts.
                    dest = getattr(error,'filename2',None)
                    if (attempt==3 or getattr(error,'winerror',None) not in (5,32)
                            or not dest or Path(dest).resolve()!=audit.output/'progress.json'):
                        raise
                    time.sleep(0.5 * (2**attempt))
    except (OSError, ValueError, TypeError, KeyError) as error:
        result = dict(completed=False, errors=[str(error)])
    print(json.dumps(result), flush=True)
    return 0 if result['completed'] or args.operation == 'inspect' else 1


if __name__ == '__main__':
    raise SystemExit(main())
