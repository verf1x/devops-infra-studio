$ErrorActionPreference = 'Stop'
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 -X utf8 "$PSScriptRoot/lab.py" @args
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    & python -X utf8 "$PSScriptRoot/lab.py" @args
} else {
    Write-Output 'Python 3.10+ required'
    exit 2
}
exit $LASTEXITCODE
