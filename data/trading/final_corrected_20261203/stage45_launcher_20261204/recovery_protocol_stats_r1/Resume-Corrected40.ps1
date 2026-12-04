param(
    [ValidateSet('Run','Report','Preflight')][string]$Mode='Run',
    [switch]$Publish
)
$ErrorActionPreference='Stop'
$support=Split-Path $PSScriptRoot -Parent
$projectRoot=Split-Path (Split-Path $support -Parent) -Parent
$experimentPython=Join-Path $projectRoot 'outputs\bfcl_trading_v1\.venv\Scripts\python.exe'
$documentPython=Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
$reportRoot=Join-Path $projectRoot 'outputs\bfcl_corrected_final_20261203\stage45_rerun\analysis\new40'
Set-Location -LiteralPath $projectRoot
& $experimentPython -X utf8 (Join-Path $support 'precheck.py')
if ($LASTEXITCODE -ne 0) { throw 'Original frozen preflight failed; no paid request sent.' }
& $experimentPython -X utf8 (Join-Path $PSScriptRoot 'resume_fixed.py') inspect
if ($LASTEXITCODE -ne 0) { throw 'Recovery preflight failed; no paid request sent.' }
if ($Mode -eq 'Preflight') { exit 0 }
$launchLock=[System.IO.File]::Open((Join-Path $support 'launcher.lock'),[System.IO.FileMode]::OpenOrCreate,[System.IO.FileAccess]::ReadWrite,[System.IO.FileShare]::None)
$runExit=0
try {
    if ($Mode -eq 'Run') {
        & $experimentPython -X utf8 (Join-Path $PSScriptRoot 'resume_fixed.py') resume --paid
        $runExit=$LASTEXITCODE
    }
} finally {
    try {
        & $experimentPython -X utf8 (Join-Path $support 'summarize.py')
        if ($LASTEXITCODE -ne 0) { throw 'Derived verification failed; originals retained.' }
        & $documentPython -X utf8 (Join-Path $support 'render.py')
        if ($LASTEXITCODE -ne 0) { throw 'Rendering failed; CSV retained.' }
        if ($Publish) {
            & $experimentPython -X utf8 (Join-Path $support 'publish.py')
            if ($LASTEXITCODE -ne 0) { throw 'Publication failed; reports retained. Retry -Mode Report -Publish, not the model.' }
        }
        Write-Host "Reports saved: $reportRoot"
    } finally { $launchLock.Dispose() }
}
exit $runExit
