param(
    [ValidateSet('Run','Report','Preflight')][string]$Mode='Run',
    [switch]$Publish
)
$ErrorActionPreference='Stop'
$projectRoot=Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$experimentPython=Join-Path $projectRoot 'outputs\bfcl_trading_v1\.venv\Scripts\python.exe'
$documentPython=Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
$entry=Join-Path $projectRoot 'outputs\bfcl_corrected_final_20261203\stage45.py'
$reportRoot=Join-Path $projectRoot 'outputs\bfcl_corrected_final_20261203\stage45_rerun\analysis\new40'
Set-Location -LiteralPath $projectRoot
if (!(Test-Path -LiteralPath $experimentPython) -or !(Test-Path -LiteralPath $documentPython)) { throw 'Existing Python runtime missing; no environment is rebuilt.' }
& $experimentPython -X utf8 (Join-Path $PSScriptRoot 'precheck.py')
if ($LASTEXITCODE -ne 0) { throw 'Frozen preflight failed; no paid request sent.' }
if ($Mode -eq 'Preflight') { exit 0 }
$launchLock=[System.IO.File]::Open((Join-Path $PSScriptRoot 'launcher.lock'),[System.IO.FileMode]::OpenOrCreate,[System.IO.FileAccess]::ReadWrite,[System.IO.FileShare]::None)
$runExit=0
try {
    if ($Mode -eq 'Run') {
        if (![bool]$env:OPENAI_API_KEY) { throw 'OPENAI_API_KEY is not set in this PowerShell. No key value is read from files or displayed.' }
        # Frozen resume skips every new-version terminal summary, including failure.
        # The frozen parent batch lock independently prevents a duplicate collector.
        & $experimentPython -X utf8 $entry resume --paid
        $runExit=$LASTEXITCODE
    }
} finally {
    try {
        & $experimentPython -X utf8 (Join-Path $PSScriptRoot 'summarize.py')
        if ($LASTEXITCODE -ne 0) { throw 'Derived report verification failed; original results retained.' }
        & $documentPython -X utf8 (Join-Path $PSScriptRoot 'render.py')
        if ($LASTEXITCODE -ne 0) { throw 'Report rendering failed; CSV retained.' }
        if ($Publish) {
            $proof=Get-Content -LiteralPath (Join-Path $reportRoot 'verification.json') -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($proof.new_physical_requests -gt 0) {
                & $experimentPython -X utf8 (Join-Path $PSScriptRoot 'publish.py')
                if ($LASTEXITCODE -ne 0) { throw 'GitHub publication failed; use -Mode Report -Publish after fixing Git access. No API rerun needed.' }
            } else { Write-Host 'No paid requests: no result publication attempted.' }
        }
        Write-Host "Reports saved: $reportRoot"
    } finally { $launchLock.Dispose() }
}
exit $runExit
