$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) { throw 'Install .NET 10 runtime first.' }
if (-not ((dotnet --list-runtimes) -match '^Microsoft.NETCore.App 10\.')) { throw '.NET 10 runtime is missing.' }
$py = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $py)) {
    python -c "import sys; assert sys.version_info[:2] == (3,13), 'Use Python 3.13 x64'"
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 is required for this lock.' }
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'venv creation failed.' }
}
& $py -m pip install -r requirements-lock-win-py313.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
& $py -B cli.py doctor
if ($LASTEXITCODE -ne 0) { throw 'Doctor failed.' }
& $py -B cli.py replay
if ($LASTEXITCODE -ne 0) { throw 'Replay mismatch.' }
Write-Output 'Ready. Run .\.venv\Scripts\python.exe cli.py duel --a dh --b blood-dk --games 2'
