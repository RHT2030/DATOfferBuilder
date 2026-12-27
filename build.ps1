param([switch]$SingleFile)
# Build into a new release directory. PyInstaller COLLECT cleans its target,
# so never point it at the live directory containing the user's data.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$buildPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $buildPython)) { throw 'Create the Python 3.11 environment and install requirements.txt first.' }
$buildId = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$workDir = Join-Path $PSScriptRoot ".build-temp\$buildId"
$distDir = Join-Path $PSScriptRoot "releases\$buildId"
New-Item -ItemType Directory -Path $workDir, $distDir | Out-Null
$previousTemp = $env:TEMP
$previousTmp = $env:TMP
try {
    $env:TEMP = $workDir
    $env:TMP = $workDir
    & $buildPython -B -m pytest tests -q -p no:cacheprovider
    if ($LASTEXITCODE -ne 0) { throw 'Tests failed. Build stopped.' }
    $options = @()
    if ($SingleFile) { $options = @('--', '--single-file') }
    & $buildPython -B -m PyInstaller --distpath $distDir --workpath $workDir DATOfferBuilder.spec @options
    if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }
    Write-Host "Built $distDir. The live app and saved records are unchanged."
} finally {
    $env:TEMP = $previousTemp
    $env:TMP = $previousTmp
}
