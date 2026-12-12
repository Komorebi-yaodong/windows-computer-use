param(
    [string]$Python = ".venv\package\Scripts\python.exe",
    [string]$ISCC = "",
    [switch]$SkipInstaller
)
$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    & $Python packaging/prepare.py
    if ($LASTEXITCODE -ne 0) { throw "Build preparation failed" }
    & $Python -m PyInstaller --noconfirm packaging/desktop.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
    if (-not $SkipInstaller) {
        if (-not $ISCC) {
            $candidate = Get-Command ISCC.exe -ErrorAction SilentlyContinue
            if ($candidate) { $ISCC = $candidate.Source }
        }
        if (-not $ISCC) { throw "Pass -ISCC with the path to Inno Setup ISCC.exe" }
        & $ISCC packaging/installer.iss
        if ($LASTEXITCODE -ne 0) { throw "Installer compilation failed" }
    }
    Get-ChildItem dist -Filter '*.exe' | ForEach-Object {
        $digest = Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256
        ($digest.Hash.ToLowerInvariant() + '  ' + $_.Name) | Set-Content -LiteralPath ($_.FullName + '.sha256') -Encoding ascii
        $digest
    }
} finally { Pop-Location }
