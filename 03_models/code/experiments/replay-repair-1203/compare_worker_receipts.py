"""Compare the two machines' already executed games without replaying any locally."""
import argparse
import base64
import gzip
import hashlib
import json
import re
from pathlib import Path

from remote_inventory import STAGE, dispatch


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def collect(root):
    """This function also runs unchanged in the worker's standard-library Python."""
    output = {}
    for path in sorted((root/'game-status').glob('*.json')):
        entry = read(path)['entry']
        if entry['status'] != 'scanned':
            continue
        rid = entry['replay_id']
        result = root/'replays'/rid/'alignment.json'
        raw = result.read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry['result_sha256']:
            raise ValueError(f'Alignment hash mismatch: {rid}')
        report = json.loads(raw.decode('utf-8-sig'))
        keyed = {k: report[k] for k in ('replay_id','sha256','version','actions','steps','segments','choices')}
        encoded = json.dumps(keyed, sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode()
        output[rid] = [entry['source_sha256'],entry['artifact_sha256'],len(report['steps']),
                       hashlib.sha256(encoded).hexdigest()]
    return output


def main(job, local):
    import inspect
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', job):
        raise ValueError('Invalid job')
    root = dispatch.ROOT + '/local/replay-repair-1203/worker/' + job + '/results'
    code = ('import hashlib,json\nfrom pathlib import Path\n'+inspect.getsource(read)+'\n'+
            inspect.getsource(collect)+'\n'+
            f"p=Path({root!r});print(json.dumps(dict(receipts=collect(p),"
            "version=read(p/'audit-version.json'),"
            "summary=read(p/'ledger.json')['summary'] if (p/'ledger.json').exists() else None)))")
    source = base64.b64encode(gzip.compress(code.encode())).decode()
    remote = json.loads(dispatch.invoke(f"""$code="import base64,gzip;exec(gzip.decompress(base64.b64decode('{source}')))"
$code | & $py -B -
if ($LASTEXITCODE -ne 0) {{throw 'Reading audit receipts failed'}}
"""))
    before = collect(local)
    after = remote['receipts']
    version = read(local/'audit-version.json')
    checks = {k: version[k]==remote['version'][k] for k in ('code','data','assemblies','diagnostic_restarts')}
    shared = sorted(before.keys() & after.keys())
    report = dict(job=job, local_rows=len(before), remote_rows=len(after), compared=len(shared),
                  identical=sum(before[k]==after[k] for k in shared), version_checks=checks,
                  differences={k:{'local':before[k], 'remote':after[k]} for k in shared if before[k]!=after[k]},
                  remote_summary=remote['summary'])
    dest = STAGE/'5080'/f'{job}-parity.json'
    dest.write_text(json.dumps(report, indent=2), 'utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='differences'}))
    if not all(checks.values()) or len(shared)!=len(before) or not shared or report['differences']:
        raise SystemExit(1)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('job')
    cli.add_argument('local_batch', type=Path)
    options = cli.parse_args()
    main(options.job, options.local_batch)
