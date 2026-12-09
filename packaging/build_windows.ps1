[CmdletBinding()]
param([switch]$SkipInstall, [switch]$SkipSmoke, [string]$OutputRoot)
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
if ($env:OS -ne "Windows_NT") { throw "Build must run on Windows." }
$Root = Split-Path -Parent $PSScriptRoot
if (-not $OutputRoot) { $OutputRoot = $Root }
$OutputRoot = [IO.Path]::GetFullPath($OutputRoot)
$Dist = Join-Path $OutputRoot "dist"
$Build = Join-Path $OutputRoot "build"
Push-Location $Root
try {
    if (-not (Test-Path ".venv/Scripts/python.exe")) {
        & py -3.12-64 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw "Python 3.12 x64 is required." }
    }
    $Python = (Resolve-Path ".venv/Scripts/python.exe").Path
    & $Python -c "import struct,sys; assert struct.calcsize('P')==8 and sys.version_info[:2]==(3,12)"
    if ($LASTEXITCODE -ne 0) { throw "The build venv must use Python 3.12 x64." }
    if (-not $SkipInstall) {
        & $Python -m pip install -r requirements-gui.lock -r packaging/requirements-build.txt
        if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
    }
    & $Python -m pip check
    if ($LASTEXITCODE -ne 0) { throw "Build dependencies are inconsistent." }
    $env:QT_QPA_PLATFORM = "offscreen"
    & $Python -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Windows test suite failed." }
    Remove-Item Env:QT_QPA_PLATFORM
    $manifest = @()
    foreach ($edition in @("service", "engineering")) {
        $env:CRANEDIAG_EDITION = $edition
        $App = if ($edition -eq "service") { "CraneDiag-Service" } else { "CraneDiag-Engineering" }
        & $Python -m PyInstaller --noconfirm --distpath $Dist --workpath (Join-Path $Build $edition) packaging/cranediag.spec
        if ($LASTEXITCODE -ne 0) { throw "Build failed: $App" }
        $Exe = Join-Path $Dist "$App/$App.exe"
        if (-not (Test-Path $Exe)) { throw "Executable missing: $App" }
        if (-not $SkipSmoke) {
            $Out = Join-Path ([IO.Path]::GetTempPath()) ("cranediag-$edition-" + [guid]::NewGuid())
            $env:QT_QPA_PLATFORM = "offscreen"
            try {
                $Arg = '--smoke-report "' + $Out + '"'
                $Proc = Start-Process -FilePath $Exe -WorkingDirectory ([IO.Path]::GetTempPath()) -ArgumentList $Arg -PassThru -WindowStyle Hidden
                if (-not $Proc.WaitForExit(45000)) {
                    $Proc.Kill()
                    throw "Frozen offline smoke timed out: $App"
                }
                if ($Proc.ExitCode -ne 0 -or -not (Test-Path (Join-Path $Out "report.json"))) {
                    throw "Frozen offline smoke failed: $App"
                }
                $Data = Get-Content (Join-Path $Out "report.json") -Raw -Encoding UTF8 | ConvertFrom-Json
                if ($Data.finding.state -ne "TRIGGERED" -or $Data.schema_version -ne "1.0") {
                    throw "Unexpected report: $App"
                }
            } finally {
                Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
            }
        }
        $hash = (Get-FileHash $Exe -Algorithm SHA256).Hash.ToLowerInvariant()
        $manifest += "$hash  $App/$App.exe"
    }
    $manifest | Set-Content -Encoding ascii (Join-Path $Dist "SHA256SUMS.txt")
} finally {
    Remove-Item Env:CRANEDIAG_EDITION -ErrorAction SilentlyContinue
    Pop-Location
}
