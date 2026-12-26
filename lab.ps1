$ErrorActionPreference = 'Stop'
foreach ($command in 'py', 'python', 'python3') {
    if (Get-Command $command -CommandType Application -ErrorAction SilentlyContinue) {
        $options = @()
        if ($command -eq 'py') { $options = @('-3') }
        & $command @options -c 'import sys; sys.exit(sys.version_info < (3,10))'
        if ($LASTEXITCODE -eq 0) {
            & $command @options -X utf8 "$PSScriptRoot/lab.py" @args
            exit $LASTEXITCODE
        }
    }
}
Write-Output 'Нужен Python 3.10 или новее.'
exit 2
