"""Package one audit batch for the development machine with relocatable artifact paths."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

from freeze_runtime import STAGE, digest


def affected_rows(rows, plan_path):
    plan = json.loads(plan_path.read_text('utf-8-sig'))
    fixes = plan['fixes']
    causes = {fix['cause'] for fix in fixes}
    if not causes or len(causes) != len(fixes) or not all(causes):
        raise ValueError('Each verified fix needs its own distinct cause')
    if len(causes) < 5 and not str(plan.get('early_reason') or '').strip():
        raise ValueError('Collect five causes or document the tail/major-blocker exception')
    hits = {}
    for fix in fixes:
        proof = (plan_path.parent / fix['proof']).resolve(strict=True)
        if not proof.is_file() or digest(proof) != fix['proof_sha256']:
            raise ValueError(f"Fix proof differs: {fix['cause']}")
        if not fix['hits']:
            raise ValueError(f"Fix has no affected games: {fix['cause']}")
        for hit in fix['hits']:
            if type(hit['event']) is not int or hit['event'] < 0:
                raise ValueError('A hit needs a recorded event index')
            hits.setdefault(hit['replay_id'], set()).add(hit['source_sha256'])
    selected = [row for row in rows if row['replay_id'] in hits]
    if len(selected) != len(hits) or any(
            hits[row['replay_id']] != {row['source_sha256']} for row in selected):
        raise ValueError('An affected game is missing or conflicts with the frozen source hash')
    return selected


def pack(args):
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', args.name):
        raise ValueError('Invalid package name')
    release = STAGE/'releases'/args.release
    frozen = json.loads((release/'freeze.json').read_text('utf-8'))['files']
    rows = json.loads(args.manifest.read_text('utf-8-sig'))
    if (args.purpose == 'affected') != bool(args.impact_plan):
        raise ValueError('Use --impact-plan only for an affected replay batch')
    if args.impact_plan:
        if args.limit:
            raise ValueError('An affected manifest must retain all evidenced hits')
        rows = affected_rows(rows, args.impact_plan)
    if args.limit:
        rows = rows[:args.limit]
    spool = (STAGE/'5080').resolve(strict=True)
    if spool.drive.upper() != 'D:':
        raise RuntimeError(f'Transfer spool must resolve to the local D: volume: {spool}')
    dest = spool/(args.name + '.zip')
    if dest.exists():
        raise FileExistsError(f'Package exists. Use the existing sealed package or a new job name: {dest}')
    if not rows or any(not re.fullmatch(r'[a-zA-Z0-9_-]+', row['replay_id']) for row in rows):
        raise ValueError('Empty or invalid replay manifest')
    for key in ('replay_id', 'match_key', 'source_sha256'):
        if len({row[key] for row in rows}) != len(rows):
            raise ValueError(f'Duplicate manifest {key}')
    hashes = {}
    with ZipFile(dest.with_suffix('.partial'), 'w', compression=ZIP_DEFLATED, compresslevel=2) as bundle:
        intent = dict(purpose=args.purpose, release=args.release, manifest_sha256=digest(args.manifest))
        if args.impact_plan:
            intent['impact_plan_sha256'] = hashes['impact-plan.json'] = digest(args.impact_plan)
            bundle.write(args.impact_plan, 'impact-plan.json')
            plan = json.loads(args.impact_plan.read_text('utf-8-sig'))
            for fix in plan['fixes']:
                proof = (args.impact_plan.parent / fix['proof']).resolve(strict=True)
                expected = fix['proof_sha256']
                key = 'impact-proofs/' + expected + '.json'
                if key not in hashes:
                    data = proof.read_bytes()
                    if sha256(data).hexdigest() != expected:
                        raise ValueError(f"Fix evidence changed during packing: {fix['cause']}")
                    hashes[key] = expected
                    bundle.writestr(key, data)
        desc = json.dumps(intent, ensure_ascii=False).encode('utf-8')
        bundle.writestr('purpose.json', desc)
        hashes['purpose.json'] = sha256(desc).hexdigest()
        gate = STAGE/'replay_completion.py'
        hashes[gate.name] = digest(gate)
        bundle.write(gate, gate.name)
        for name, expected in frozen.items():
            source = release/name
            if digest(source) != expected:
                raise ValueError(f'Frozen dependency differs: {name}')
            bundle.write(source, name)
        for row in rows:
            key = 'inputs/'+row['replay_id']+'.ssr.json'
            source = Path(row['artifact_path'])
            hashes[key] = digest(source)
            bundle.write(source, key)
            row['artifact_path'] = key
        body = json.dumps(rows, ensure_ascii=False).encode('utf-8')
        bundle.writestr('batch.json', body)
        hashes['batch.json'] = sha256(body).hexdigest()
        bundle.writestr('hashes.json', json.dumps(frozen | hashes))
    dest.with_suffix('.partial').replace(dest)
    print(dest, len(rows), digest(dest), flush=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('release')
    cli.add_argument('manifest', type=Path)
    cli.add_argument('name')
    cli.add_argument('--limit', type=int)
    cli.add_argument('--purpose', choices=('first-scan', 'affected', 'final'), required=True)
    cli.add_argument('--impact-plan', type=Path)
    pack(cli.parse_args())
