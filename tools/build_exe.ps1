param(
    [string]$Python = "python",
    [string]$Venv = ".venv-build",
    [switch]$OneFile
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (Get-Process Harmony -ErrorAction SilentlyContinue) {
    throw "Close Harmony.exe before rebuilding: Windows will not overwrite a running executable."
}

if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) {
    Write-Host "Creating the build environment in $Venv..."
    & $Python -m venv $Venv
}

$venvPython = Join-Path $Venv "Scripts\python.exe"
$venvPyInstaller = Join-Path $Venv "Scripts\pyinstaller.exe"

Write-Host "Installing/updating PyInstaller in the local environment..."
& $venvPython -m pip install --upgrade pip
$requirements = Join-Path $root "requirements-dev.txt"
if (Test-Path $requirements) {
    & $venvPython -m pip install -r $requirements
} else {
    & $venvPython -m pip install pyinstaller
}

$mode = if ($OneFile) { "--onefile" } else { "--onedir" }
$exe = if ($OneFile) { "dist\Harmony.exe" } else { "dist\Harmony\Harmony.exe" }

Write-Host "Building Harmony ($mode, no console)..."
& $venvPyInstaller --noconfirm --clean --noconsole --name Harmony $mode `
    --icon "web\logo.ico" --add-data "web;web" --add-data "data;data" `
    --log-level WARN run.py

if (-not (Test-Path $exe)) {
    throw "$exe was not created"
}

# PyInstaller leaves a similar stub in build\Harmony. It is not the
# distributable executable and fails with "Failed to load Python DLL" if opened.
$stub = "build\Harmony\Harmony.exe"
if (Test-Path $stub) {
    Remove-Item $stub -Force
    Write-Host "Removed the intermediate executable build\Harmony\Harmony.exe."
}

$total = (Get-ChildItem "dist" -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host ("Done: {0} ({1:N1} MB total)" -f (Resolve-Path $exe), ($total / 1MB))
if ($OneFile) {
    Write-Host "Single file: dist\Harmony.exe (web/ and data/ are bundled inside)."
} else {
    Write-Host "Always use dist\Harmony\Harmony.exe; build\Harmony is not the final app."
    Write-Host "Do not move Harmony.exe alone: the _internal folder must stay next to it."
}
Write-Host "Launching again opens the existing window; use --replace to restart it."
Write-Host "Stop it from the UI (Quit Harmony) or with: Stop-Process -Name Harmony"
