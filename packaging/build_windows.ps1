param(
    [string]$Python = "",
    [switch]$SkipTests,
    [switch]$NoZip
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

if (-not $Python) {
    $condaPy = "C:\ProgramData\miniconda3\envs\harnesswk\python.exe"
    if (Test-Path $condaPy) {
        $Python = $condaPy
    } else {
        $Python = "python"
    }
}

# Ensure conda Library\bin and DLLs are on PATH so PyInstaller resolves native DLLs cleanly
$PythonDir = Split-Path -Parent (Resolve-Path $Python -ErrorAction SilentlyContinue)
if ($PythonDir) {
    $ExtraPaths = @(
        (Join-Path $PythonDir "Library\bin"),
        (Join-Path $PythonDir "DLLs"),
        $PythonDir
    ) | Where-Object { Test-Path $_ }
    if ($ExtraPaths.Count -gt 0) {
        $env:PATH = ($ExtraPaths -join ";") + ";" + $env:PATH
    }
}

Write-Host "[1/6] Using Python: $Python"
& $Python -c "import PyInstaller; print('PyInstaller', PyInstaller.__version__)"
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller is not installed. Run: $Python -m pip install pyinstaller"
}

if (-not $SkipTests) {
    Write-Host "[2/6] Running pytest and offline Unity C# compile check..."
    & $Python -m pytest -q
    if ($LASTEXITCODE -ne 0) {
        throw "Unit tests failed; aborting build."
    }
    $CsCheck = Join-Path $PSScriptRoot "check_unity_csharp.py"
    if (Test-Path $CsCheck) {
        & $Python $CsCheck --all-installed
        if ($LASTEXITCODE -ne 0) {
            throw "Unity C# compile check failed; aborting build."
        }
    }
} else {
    Write-Host "[2/6] Skipping pytest (-SkipTests)."
}

$IconPath = Join-Path $PSScriptRoot "GameDevHarness.ico"
if (-not (Test-Path $IconPath)) {
    Write-Host "[3/6] Generating GameDevHarness.ico..."
    & $Python (Join-Path $PSScriptRoot "generate_icon.py")
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to generate icon."
    }
} else {
    Write-Host "[3/6] Icon exists: $IconPath"
}

Write-Host "[4/6] Building dist\GameDevHarness\GameDevHarness.exe..."
& $Python -m PyInstaller --noconfirm --clean (Join-Path $PSScriptRoot "GameDevHarness.spec")
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed."
}

$DistDir = Join-Path $RepoRoot "dist\GameDevHarness"
$ExePath = Join-Path $DistDir "GameDevHarness.exe"
if (-not (Test-Path $ExePath)) {
    throw "Expected executable not found: $ExePath"
}

Write-Host "[5/6] Running post-build smoke tests on GameDevHarness.exe..."
& $Python (Join-Path $PSScriptRoot "smoke_test_exe.py") $ExePath
if ($LASTEXITCODE -ne 0) {
    throw "Post-build smoke test failed."
}

# Add user-facing quickstart guide beside GameDevHarness.exe (UTF-8 with BOM for Windows Notepad)
$ReadmeSrc = Join-Path $PSScriptRoot "release_readme.txt"
if (Test-Path $ReadmeSrc) {
    $ReadmeDst = Join-Path $DistDir "使用说明.txt"
    $text = [System.IO.File]::ReadAllText($ReadmeSrc, [System.Text.UTF8Encoding]::new($false))
    [System.IO.File]::WriteAllText($ReadmeDst, $text, [System.Text.UTF8Encoding]::new($true))
}

if (-not $NoZip) {
    Write-Host "[6/6] Packaging release zip archive..."
    & $Python (Join-Path $PSScriptRoot "make_release_zip.py") $DistDir
    if ($LASTEXITCODE -ne 0) {
        throw "Release zip creation failed."
    }
} else {
    Write-Host "[6/6] Skipping zip archive (-NoZip)."
}

Write-Host "Build succeeded: $ExePath"
