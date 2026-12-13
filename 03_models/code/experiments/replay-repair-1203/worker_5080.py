"""Stage a sealed replay batch and run it on an idle development machine."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from uuid import uuid4
from zipfile import ZipFile

from replay_completion import digest
import remote_inventory as link

STAGE = link.STAGE
REMOTE = link.dispatch.ROOT + '/local/replay-repair-1203/worker'
PROCESSES = r"""
$busy=@(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe' OR Name='dotnet.exe' OR Name='cmd.exe'" |
    Where-Object {$_.CommandLine -match 'continue_b\.py|(^|[ /\\])[^ /\\]*ppo[^ /\\]*\.py|train_.*\.py|evaluate\.py|audit_batch_3702\.py|replay-audit-entry\.py|replay-gate-[0-9a-f]+\.py resume'})
$ours=@($busy | Where-Object {
    $_.CommandLine -and $_.CommandLine.Replace('\','/').Contains($job + '/')
})
"""
IDLE = r"""
if ($ours.Count) { "Existing worker PID $($ours.ProcessId -join ',')"; exit 0 }
if ($busy.Count) { throw "Model training, evaluation, or replay audit is active: $($busy.ProcessId -join ',')" }
"""


def upload(path, remote):
    cfg = json.loads((link.dispatch.CONFIG / 'connection.json').read_text('utf-8-sig'))
    subprocess.run(['scp', '-q', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                    '-o', 'IdentitiesOnly=yes', '-o', 'ConnectTimeout=12',
                    '-o', 'HostKeyAlias=' + cfg['host_key_alias'],
                    '-o', 'UserKnownHostsFile=' + str(link.dispatch.CONFIG / 'codex_gpu_known_hosts'),
                    '-i', str(link.dispatch.CONFIG / 'codex_gpu_lan_ed25519'),
                    '-P', str(cfg['port']), '-o', 'User=' + cfg['username'],
                    path.name, cfg['tailscale_address'] + ':' + remote], cwd=path.parent, check=True, timeout=600)


def init(name):
    return f"$workerRoot='{REMOTE}';$job='{REMOTE}/{name}';"


def ensure_helper():
    source = STAGE / 'replay_completion.py'
    expected = digest(source)
    path = f'{REMOTE}/replay-gate-{expected}.py'
    available = link.dispatch.invoke(f"""
if ((Test-Path -LiteralPath '{path}') -and
    (Get-FileHash -LiteralPath '{path}').Hash -eq '{expected}') {{'ready'}}
""")
    if available != 'ready':
        temporary = path + '.' + uuid4().hex
        upload(source, temporary)
        link.dispatch.invoke(f"""
if ((Get-FileHash -LiteralPath '{temporary}').Hash -ne '{expected}') {{throw 'Worker helper transfer differs'}}
if (Test-Path -LiteralPath '{path}') {{
    if ((Get-FileHash -LiteralPath '{path}').Hash -ne '{expected}') {{throw 'Installed worker helper differs'}}
    Remove-Item -LiteralPath '{temporary}'
}} else {{
    try {{ Move-Item -LiteralPath '{temporary}' -Destination '{path}' }}
    catch {{
        if (!(Test-Path -LiteralPath '{path}') -or
            (Get-FileHash -LiteralPath '{path}').Hash -ne '{expected}') {{throw}}
        Remove-Item -LiteralPath '{temporary}'
    }}
}}
""")
    return path


def archive_metadata(archive):
    with ZipFile(archive) as bundle:
        return sha256(bundle.read('hashes.json')).hexdigest()


def start(name, workers, archive, upload_payload=True):
    seal = archive_metadata(archive)
    expected = digest(archive)
    initial = link.dispatch.invoke(init(name) + PROCESSES + IDLE + r"""
[void](New-Item -ItemType Directory -Force -Path $workerRoot)
if (Test-Path -LiteralPath "$job.zip") {
    if ((Get-FileHash -LiteralPath "$job.zip").Hash -eq '""" + expected + """') {'staged'}
    else {throw 'A different archive already exists for this job name'}
} else {'absent'}
""")
    if initial.startswith('Existing worker PID'):
        print(initial, flush=True)
        return
    if initial == 'absent' and not upload_payload:
        raise SystemExit('The archive has not been staged on the 5080. Use start.')
    helper = ensure_helper()
    temporary = ''
    if initial == 'absent':
        temporary = f'{REMOTE}/{name}.{uuid4().hex}.zip'
        print(f'Transferring {archive}', flush=True)
        upload(archive, temporary)
    script = init(name) + f"$temporary='{temporary}';" + r"""
$lock=[IO.File]::Open("$workerRoot/launch.lock",'OpenOrCreate','ReadWrite','None')
try {
""" + PROCESSES + IDLE + f"""
if (!(Test-Path -LiteralPath "$job.zip")) {{
    if (!$temporary) {{throw 'Archive is absent'}}
    Move-Item -LiteralPath $temporary -Destination "$job.zip"
}} elseif ($temporary) {{
    if ((Get-FileHash -LiteralPath "$job.zip").Hash -ne '{expected}') {{throw 'Concurrent archive differs'}}
    Remove-Item -LiteralPath $temporary
}}
[void](New-Item -ItemType Directory -Force -Path $job)
$key=[DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ')
$cfg=New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{{ShowWindow=[uint16]0}}
$cmd="cmd.exe /d /c $py -B -u {helper} resume --remote --runtime $job/ --archive $job.zip --archive-sha {expected} --seal-sha {seal} --workers {workers} 1>worker-$key.log 2>worker-$key.err"
$r=Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine=$cmd;CurrentDirectory=$job;ProcessStartupInformation=$cfg}}
if ($r.ReturnValue) {{throw "Could not launch worker: $($r.ReturnValue)"}}
"Worker PID $($r.ProcessId) log worker-$key.log"
}} finally {{
    $lock.Dispose()
    if ($temporary -and (Test-Path -LiteralPath $temporary)) {{Remove-Item -LiteralPath $temporary}}
}}
"""
    print(link.dispatch.invoke(script), flush=True)


def status(name, archive):
    header = init(name)
    response = link.dispatch.invoke(header + PROCESSES + r"""
$latest=Get-ChildItem -LiteralPath $job -Filter 'worker-*.err' -ErrorAction SilentlyContinue |
    Sort-Object Name -Descending | Select-Object -First 1
$verdict=$null
if ($latest -and (Test-Path -LiteralPath ($latest.FullName -replace '\.err$', '.log'))) {
    try {
        $line=Get-Content -LiteralPath ($latest.FullName -replace '\.err$', '.log') -Tail 1
        if ($line.StartsWith('{"completed":')) { $verdict=$line | ConvertFrom-Json }
    } catch { $verdict=$null }
}
$progress=$null
if (Test-Path -LiteralPath "$job/results/progress.json") {
    # Allow atomic replacement of the file while the monitor reads its snapshot.
    try {
        $share=[IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete
        $stream=[IO.File]::Open("$job/results/progress.json",'Open','Read',$share)
        try {
            $reader=[IO.StreamReader]::new($stream)
            try { $progress=$reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        } finally { $stream.Dispose() }
    }
    catch { $progress=$null }
}
[ordered]@{
    pid=@($ours|Select-Object -ExpandProperty ProcessId); completed=$false
    has_ledger=(Test-Path -LiteralPath "$job/results/ledger.json"); progress=$progress.summary;
    launch_errors=@(if ($verdict) {$verdict.errors | Select-Object -First 5});
    errors=@(if ($latest) {Get-Content -LiteralPath $latest.FullName -Tail 5}
             else {Get-Content -LiteralPath "$job/worker.err" -Tail 5 -ErrorAction SilentlyContinue})
}|ConvertTo-Json -Depth 6 -Compress
""")
    result = json.loads(response)
    if not result['pid'] and result['has_ledger']:
        seal = archive_metadata(archive)
        helper = ensure_helper()
        validation = link.dispatch.invoke(header + PROCESSES + f"""
if ($ours.Count) {{ '{{"completed": false, "errors": ["Worker is active"]}}'; exit 0 }}
& $py -B '{helper}' inspect --remote --runtime $job --seal-sha {seal}
if ($LASTEXITCODE) {{throw 'Worker verification failed to run'}}
""")
        verdict = json.loads(validation.splitlines()[-1])
        verdict['validation_errors'] = len(verdict['errors'])
        verdict['errors'] = verdict['errors'][:10]
        result.update(verdict)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('start', 'resume', 'status'))
    parser.add_argument('name')
    parser.add_argument('--archive', type=Path, help='Path to the sealed package on this machine')
    parser.add_argument('--workers', type=int, choices=range(1, 9), default=3)
    args = parser.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', args.name):
        parser.error('Invalid job identifier')
    archive = (args.archive or STAGE / '5080' / (args.name + '.zip')).resolve()
    if args.operation == 'status':
        status(args.name, archive)
    elif args.archive and archive.drive.upper() != 'D:':
        parser.error(f'Sealed package must resolve to the local D: volume: {archive}')
    elif not archive.is_file():
        parser.error(f'Sealed package is missing: {archive}')
    else:
        start(args.name, args.workers, archive, upload_payload=args.operation == 'start')
