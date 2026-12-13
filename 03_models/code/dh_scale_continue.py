"""Continue the registered Windows 5080 PPO run after its current trainer exits."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import msvcrt
from pathlib import Path
import shutil
import subprocess
import sys
import traceback
from zipfile import ZipFile


ROOT = Path.cwd()
OUT = ROOT / 'local/dh-scale-ppo-1124'
PACKAGE = 'e652af91343c5653cbc5b8568dd7981b2fd12001eb946740bb6e9ffd10dd5416'
CORE = 'aee8ba870fe3c2428a4d3519d244a7f6417050ad9161fc346e89874b1bd35f90'
TRIAL = '23c138b8d6aab931d90aab83650a79fd4b9a3d5d0bf433003fe3f66383401a6d'


def publish(path, data):
    temp = path.with_name(path.name + '.pending')
    temp.write_bytes(data)
    temp.replace(path)


def json_bytes(data):
    return (json.dumps(data, indent=2) + '\n').encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(generation, archive_sha, pids):
    label = f'runtime-v{generation}'
    parent = f'runtime-v{generation-1}'
    log_prefix = f'driver-v{generation}'
    archive = OUT/f'patch-generation-{generation}.zip'
    if sha(archive.read_bytes()) != archive_sha:
        raise ValueError('Patch archive hash mismatch')
    with ZipFile(archive) as package:
        core = package.read('SabberStoneCore.dll')
        manifest = package.read(f'runtime-change-v{generation}.json')
        if generation == 3:
            driver = package.read('dh_scale_trial.py').replace(
                b'bridge_dll=BRIDGE, mirror_decks=False, compact=True, **TOOLS)',
                b'bridge_dll=BRIDGE, mirror_decks=False, compact=True, audit=True, **TOOLS)')
        else:
            driver = (OUT/'code/dh_scale_trial.py').read_bytes()
    spec = json.loads(manifest)
    engine_sha = spec['runtime_files']['SabberStoneCore.dll']['active']
    if spec['blind_engine'] != label or sha(core) != engine_sha or sha(driver) != TRIAL:
        raise ValueError('Engine or evaluation driver hash mismatch')
    if generation == 3 and engine_sha != CORE:
        raise ValueError('Unexpected generation 3 engine')
    fixed = OUT/label
    fixed.mkdir(exist_ok=True)
    for src in (OUT/parent).iterdir():
        if src.is_file() and src.name != 'SabberStoneCore.dll':
            shutil.copy2(src, fixed/src.name)
    publish(fixed/'SabberStoneCore.dll', core)
    # A live trainer already has its v2 DLL open. Wait on its original process.
    if pids:
        ids = ','.join(str(int(pid)) for pid in pids)
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',
                        f'Get-Process -Id {ids} -ErrorAction SilentlyContinue | Wait-Process'], check=True)
    if (OUT/'blind-4096/results.json').exists():
        return 0
    bounds = {arm: int(max((OUT/arm).glob('update-*.json')).stem.split('-')[1]) for arm in ('compact','deep')}
    receipt = OUT/f'{label}-start.json'
    previous = OUT/f'runtime-change-v{generation-1}.json'
    if not receipt.exists():
        if json.loads((OUT/'runtime-change.json').read_text('utf-8'))['blind_engine'] != parent:
            raise ValueError('Unexpected active rules')
        if list((OUT/'blind-4096').glob('*.json')):
            raise ValueError('Existing blind results need a separate comparison on the same engine')
        shutil.copy2(OUT/'runtime-change.json',previous)
        publish(receipt,json_bytes(dict(changed_utc=datetime.now(timezone.utc).isoformat(),
                   **{f'completed_with_v{generation-1}_or_older':bounds},skipped=0,sha256=engine_sha)))
    publish(OUT/'runtime-change.json',manifest)
    publish(OUT/'code/dh_scale_trial.py',driver)
    with (OUT/f'{log_prefix}.out').open('a') as out,(OUT/f'{log_prefix}.err').open('a') as err:
        result = subprocess.run([sys.executable,'-B','-u',str(OUT/'code/dh_scale_trial.py'),
                                 '--workers','6','--through','4096'],stdout=out,stderr=err)
    publish(OUT/f'{log_prefix}-status.json',json_bytes(dict(finished_utc=datetime.now(timezone.utc).isoformat(),
                                                        exit_code=result.returncode)))
    return result.returncode


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--generation',type=int,default=3)
    parser.add_argument('--archive-sha',default=PACKAGE)
    parser.add_argument('pids',nargs='*',type=int)
    args = parser.parse_args()
    if args.generation < 3 or (args.generation != 3 and args.archive_sha == PACKAGE):
        parser.error('Supply the registered patch archive digest for this generation')
    with (OUT/f'driver-v{args.generation}.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            sys.exit(0)
        try:
            sys.exit(run(args.generation,args.archive_sha,args.pids))
        except Exception:
            publish(OUT/f'driver-v{args.generation}-supervisor-error.txt',traceback.format_exc().encode())
            raise
