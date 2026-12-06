$Python = Join-Path $PSScriptRoot 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    Write-Error 'Install the backend dependencies as described in README: backend/.venv/Scripts/python.exe was not found.'
    exit 1
}

& $Python (Join-Path $PSScriptRoot 'scripts\run_local.py') @args
exit $LASTEXITCODE
