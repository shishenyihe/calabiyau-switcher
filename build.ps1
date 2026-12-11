$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$py = Get-Command python -ErrorAction Stop
$argList = @(
    '-m'
    'PyInstaller'
    '--noconfirm'
    '--clean'
    (Join-Path $PSScriptRoot 'CalabiYauSwitcher.spec')
)
& $py.Source @argList
$exitCode = $LASTEXITCODE
if ($exitCode -ne 0) {
    throw "PyInstaller failed with exit code $exitCode"
}

$exe = Join-Path $PSScriptRoot 'dist\CalabiYauSwitcher.exe'
if (-not (Test-Path -LiteralPath $exe)) {
    throw "Expected exe missing: $exe"
}
Write-Host "Built $exe"
