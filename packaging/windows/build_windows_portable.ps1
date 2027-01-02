<#
.SYNOPSIS
    Build a standalone portable Windows x64 OpenMath Desktop bundle (zero Python required).

.DESCRIPTION
    Parameterized reproducible build script for Windows workstations and CI runners:
    1. Builds the 2D WYSIWYG Web frontend (`web/dist`).
    2. Freezes the standalone `openmath-backend` sidecar via PyInstaller (`--onedir`).
    3. Builds the Tauri v2 release executable (`OpenMath Desktop.exe`).
    4. Packages `OpenMath-Windows-x64.zip` + `SHA256SUMS.txt` into `-OutDir`.

    All build caches (pip, npm, PyInstaller, Cargo target) are isolated inside `-CacheDir`
    so the script never hardcodes user-specific or drive-specific paths.
#>

[CmdletBinding()]
param(
    [string]$RepoRoot = "",
    [string]$OutDir = "",
    [string]$CacheDir = "",
    [string]$PythonExe = "",
    [string]$Version = "",
    [switch]$SkipWeb,
    [switch]$SkipBackend,
    [switch]$SkipTauri,
    [switch]$SkipSmoke
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
    $RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
} else {
    $RepoRoot = (Resolve-Path $RepoRoot).Path
}

if ([string]::IsNullOrWhiteSpace($OutDir)) {
    $OutDir = Join-Path $RepoRoot "out"
}
if ([string]::IsNullOrWhiteSpace($CacheDir)) {
    $CacheDir = Join-Path $RepoRoot ".cache"
}

if ([string]::IsNullOrWhiteSpace($PythonExe)) {
    $venvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path $venvPython) {
        $PythonExe = $venvPython
    } else {
        $cmd = Get-Command python -ErrorAction SilentlyContinue
        if ($null -eq $cmd) {
            throw "Python interpreter not found. Pass -PythonExe explicitly."
        }
        $PythonExe = $cmd.Source
    }
}

if ([string]::IsNullOrWhiteSpace($Version)) {
    $pyprojectPath = Join-Path $RepoRoot "pyproject.toml"
    $match = Select-String -Path $pyprojectPath -Pattern '^version\s*=\s*"([^"]+)"' | Select-Object -First 1
    if ($null -ne $match) {
        $Version = $match.Matches[0].Groups[1].Value
    } else {
        $Version = "0.9.8"
    }
}

# Isolate all build caches under $CacheDir
$pipCache = Join-Path $CacheDir "pip"
$npmCache = Join-Path $CacheDir "npm"
$pyiCache = Join-Path $CacheDir "pyinstaller"
$cargoTarget = Join-Path $CacheDir "cargo-target"

New-Item -ItemType Directory -Force -Path $OutDir, $pipCache, $npmCache, $pyiCache, $cargoTarget | Out-Null

$env:PIP_CACHE_DIR = $pipCache
$env:NPM_CONFIG_CACHE = $npmCache
$env:PYINSTALLER_CONFIG_DIR = $pyiCache
$env:CARGO_TARGET_DIR = $cargoTarget

Write-Host "==> Building OpenMath $Version (Windows x64 portable)"
Write-Host "    RepoRoot : $RepoRoot"
Write-Host "    OutDir   : $OutDir"
Write-Host "    CacheDir : $CacheDir"
Write-Host "    Python   : $PythonExe"

# 1. Build Web UI frontend (web/dist)
$webDir = Join-Path $RepoRoot "web"
$webDistIndex = Join-Path $webDir "dist\index.html"
if (-not $SkipWeb) {
    Write-Host "==> [1/4] Building Web 2D WYSIWYG frontend (web/dist)"
    Push-Location $webDir
    try {
        npm ci --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw "npm ci failed with exit code $LASTEXITCODE" }
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build failed with exit code $LASTEXITCODE" }
    } finally {
        Pop-Location
    }
}
if (-not (Test-Path $webDistIndex)) {
    throw "Required frontend bundle not found: $webDistIndex"
}

# 2. Freeze standalone openmath-backend sidecar via PyInstaller
$buildRoot = Join-Path $RepoRoot "build\windows-portable"
$pyiDist = Join-Path $buildRoot "pyinstaller-dist"
$pyiWork = Join-Path $buildRoot "pyinstaller-work"
$backendDir = Join-Path $pyiDist "openmath-backend"

if (-not $SkipBackend) {
    Write-Host "==> [2/4] Freezing standalone openmath-backend with PyInstaller (--onedir)"
    New-Item -ItemType Directory -Force -Path $buildRoot | Out-Null
    $extraPyiArgs = @()
    & $PythonExe -c "import openmath_excel" 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "==> Including native openmath_excel Rust extension in bundle"
        $extraPyiArgs += @("--collect-all", "openmath_excel")
    }
    & $PythonExe -c "import openmath_fem" 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "==> Including native openmath_fem Rust extension in bundle"
        $extraPyiArgs += @("--collect-all", "openmath_fem")
    }
    & $PythonExe -m PyInstaller `
        --noconfirm `
        --clean `
        --onedir `
        --name openmath-backend `
        --distpath $pyiDist `
        --workpath $pyiWork `
        --specpath $buildRoot `
        --paths $RepoRoot `
        --exclude-module pytest `
        --exclude-module _pytest `
        --exclude-module pygments `
        --exclude-module iniconfig `
        --exclude-module pluggy `
        --exclude-module playwright `
        --exclude-module mypy `
        --exclude-module ruff `
        --collect-submodules openmath `
        @extraPyiArgs `
        --collect-submodules uvicorn `
        --collect-submodules cryptography `
        --hidden-import websockets `
        --hidden-import _cffi_backend `
        --hidden-import multipart `
        --hidden-import python_multipart `
        --hidden-import PIL.Image `
        --hidden-import PIL.ImageDraw `
        --hidden-import PIL.ImageFont `
        --add-data "$(Join-Path $RepoRoot 'examples');examples" `
        --add-data "$(Join-Path $RepoRoot 'schemas');schemas" `
        --add-data "$(Join-Path $RepoRoot 'web\dist');web/dist" `
        --add-data "$(Join-Path $RepoRoot 'openmath\mcdx\xsd');openmath/mcdx/xsd" `
        --collect-all pint `
        --collect-all latex2mathml `
        (Join-Path $RepoRoot "desktop\backend_entry.py")
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE"
    }
    # Strip pip/maturin local build machine file:/// paths from bundled *.dist-info directories
    Get-ChildItem -Path $backendDir -Recurse -Include "direct_url.json" -File -ErrorAction SilentlyContinue |
        Remove-Item -Force -ErrorAction SilentlyContinue
    Get-ChildItem -Path $backendDir -Recurse -Directory -Filter "sboms" -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}

$backendExe = Join-Path $backendDir "openmath-backend.exe"
if (-not (Test-Path $backendExe)) {
    throw "Standalone backend executable missing: $backendExe"
}
$assetRoot = $backendDir
if (Test-Path (Join-Path $backendDir "_internal")) {
    $assetRoot = Join-Path $backendDir "_internal"
}
foreach ($reqAsset in @("examples", "schemas\omath.schema.json", "web\dist\index.html", "openmath\mcdx\xsd")) {
    $reqPath = Join-Path $assetRoot $reqAsset
    if (-not (Test-Path $reqPath)) {
        throw "Required bundled asset missing: $reqPath"
    }
}

# 3. Build Tauri v2 desktop binary
$tauriDir = Join-Path $RepoRoot "desktop\src-tauri"
$tauriExe = Join-Path $cargoTarget "release\openmath-desktop.exe"
if (-not $SkipTauri) {
    Write-Host "==> [3/4] Building Tauri v2 release executable (openmath-desktop.exe)"
    $prevRustFlags = $env:RUSTFLAGS
    $cargoHomePath = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE ".cargo" }
    $remapFlags = "--remap-path-prefix=$RepoRoot=/src --remap-path-prefix=$cargoHomePath=/cargo --remap-path-prefix=$($env:USERPROFILE)=/home/build -C strip=symbols"
    $env:RUSTFLAGS = if ([string]::IsNullOrWhiteSpace($prevRustFlags)) { $remapFlags } else { "$prevRustFlags $remapFlags" }
    Push-Location $tauriDir
    try {
        cargo build --release --features tauri/custom-protocol
        if ($LASTEXITCODE -ne 0) { throw "cargo build --release failed with exit code $LASTEXITCODE" }
    } finally {
        Pop-Location
        $env:RUSTFLAGS = $prevRustFlags
    }
}
if (-not (Test-Path $tauriExe)) {
    $fallbackExe = Join-Path $tauriDir "target\release\openmath-desktop.exe"
    if (Test-Path $fallbackExe) {
        $tauriExe = $fallbackExe
    } else {
        throw "Tauri executable missing: $tauriExe"
    }
}

# 4. Stage & package OpenMath-Windows-x64.zip + SHA256SUMS.txt
Write-Host "==> [4/4] Packaging standalone portable archive"
$stageDir = Join-Path $buildRoot "dist-portable"
if (Test-Path $stageDir) {
    Remove-Item -Recurse -Force $stageDir
}
New-Item -ItemType Directory -Force -Path $stageDir | Out-Null

Copy-Item $tauriExe (Join-Path $stageDir "OpenMath Desktop.exe")
Copy-Item (Join-Path $RepoRoot "desktop\register_mcdx_association.ps1") (Join-Path $stageDir "register_mcdx_association.ps1")
Copy-Item -Recurse $backendDir (Join-Path $stageDir "openmath-backend")

foreach ($docFile in @("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md")) {
    $srcDoc = Join-Path $RepoRoot $docFile
    if (Test-Path $srcDoc) {
        Copy-Item $srcDoc (Join-Path $stageDir $docFile)
    }
}

# Generate full transitive CycloneDX 1.5 SBOM matching the exact staged bundle contents
Write-Host "==> Generating full transitive CycloneDX 1.5 SBOM (bom.cdx.json)"
$stagedBackendDir = Join-Path $stageDir "openmath-backend"
$sbomRootOut = Join-Path $stageDir "bom.cdx.json"
$sbomInternalOut = Join-Path $stagedBackendDir "_internal\bom.cdx.json"
& $PythonExe -c "import json, pathlib; from openmath.sbom import generate_sbom; d = generate_sbom(r'$RepoRoot', bundle_dir=r'$stagedBackendDir'); txt = json.dumps(d, ensure_ascii=False, indent=2); pathlib.Path(r'$sbomRootOut').write_text(txt, encoding='utf-8'); pathlib.Path(r'$sbomInternalOut').write_text(txt, encoding='utf-8')"
if ($LASTEXITCODE -ne 0) {
    throw "Failed to generate bom.cdx.json for staged bundle."
}

if (-not $SkipSmoke) {
    Write-Host "==> Running standalone backend smoke check"
    $stagedBackend = Join-Path $stageDir "openmath-backend\openmath-backend.exe"
    $proc = Start-Process -FilePath $stagedBackend -ArgumentList @("serve", "--host", "127.0.0.1", "--port", "8793") -PassThru -WindowStyle Hidden
    try {
        $healthy = $false
        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Milliseconds 500
            try {
                $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8793/api/health" -TimeoutSec 2
                if ($resp.status -eq "ok") {
                    $healthy = $true
                    break
                }
            } catch {
                # keep waiting until ready
            }
        }
        if (-not $healthy) {
            throw "Smoke check failed: openmath-backend.exe did not respond on /api/health."
        }
        Write-Host "    Smoke check OK (/api/health -> ok)"
    } finally {
        if (-not $proc.HasExited) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
    }
}

$zipPath = Join-Path $OutDir "OpenMath-Windows-x64.zip"
if (Test-Path $zipPath) {
    Remove-Item -Force $zipPath
}
Compress-Archive -Path (Join-Path $stageDir "*") -DestinationPath $zipPath -Force

$hash = (Get-FileHash -Algorithm SHA256 -Path $zipPath).Hash.ToLowerInvariant()
$sumsPath = Join-Path $OutDir "SHA256SUMS.txt"
"$hash  OpenMath-Windows-x64.zip" | Set-Content -Path $sumsPath -Encoding ascii

Write-Host "==> Done: $zipPath"
Write-Host "    SHA256: $hash"
