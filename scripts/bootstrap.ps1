# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
# ui-agent skill bootstrap (ASCII-only output on purpose:
# Windows PowerShell 5.1 mis-decodes UTF-8 without BOM, so keep this file ASCII).
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File "<SKILL>\scripts\bootstrap.ps1"
#   ... -SelfTest     also run the end-to-end self test
#   ... -Force        reinstall comtypes even if present
#
# Exit codes: 0 ok / 1 no usable python / 2 comtypes install failed / 3 smoke test failed

[CmdletBinding()]
param(
    [switch]$SelfTest,
    [switch]$Force
)

$ErrorActionPreference = "Continue"
$Skill = Split-Path -Parent $PSScriptRoot
$RunPy = Join-Path $PSScriptRoot "run.py"

function Step($n, $msg) { Write-Host ("[step {0}] {1}" -f $n, $msg) -NoNewline }
function Ok($msg)  { Write-Host (" {0}" -f $msg) -ForegroundColor Green }
function Bad($msg) { Write-Host (" {0}" -f $msg) -ForegroundColor Red }

function Test-Interp([string]$exe) {
    if (-not $exe) { return $null }
    if (-not (Test-Path -LiteralPath $exe -ErrorAction SilentlyContinue)) {
        # allow bare command names such as "python"
        $cmd = Get-Command $exe -ErrorAction SilentlyContinue
        if (-not $cmd) { return $null }
        $exe = $cmd.Source
    }
    try {
        $out = & $exe -c "import sys;assert sys.version_info>=(3,9);print(sys.version.split()[0])" 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { return [pscustomobject]@{ Exe = $exe; Version = "$out".Trim() } }
    } catch { }
    return $null
}

# --------------------------------------------------------------------------
# 1. locate a usable interpreter
# --------------------------------------------------------------------------
Step 1 "python 3.9+ ..."

$candidates = New-Object System.Collections.Generic.List[string]
if ($env:PYTHON) { $candidates.Add($env:PYTHON) }
$candidates.Add("python")
$candidates.Add("python3")

# py launcher
$pyLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($pyLauncher) {
    try {
        $real = & py -3 -c "import sys;print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $real) { $candidates.Add("$real".Trim()) }
    } catch { }
}

# WorkBuddy bundled runtimes (newest first)
$wbRoot = Join-Path $env:USERPROFILE ".workbuddy\binaries\python\versions"
if (Test-Path -LiteralPath $wbRoot) {
    Get-ChildItem -LiteralPath $wbRoot -Directory -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending |
        ForEach-Object { $candidates.Add((Join-Path $_.FullName "python.exe")) }
}

# common install locations
$globRoots = @(
    "$env:LOCALAPPDATA\Programs\Python",
    "$env:ProgramFiles",
    "${env:ProgramFiles(x86)}",
    "C:\"
)
foreach ($root in $globRoots) {
    if (-not $root) { continue }
    Get-ChildItem -LiteralPath $root -Directory -Filter "Python3*" -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending |
        ForEach-Object { $candidates.Add((Join-Path $_.FullName "python.exe")) }
}

$found = $null
$seen = @{}
foreach ($c in $candidates) {
    if (-not $c -or $seen.ContainsKey($c)) { continue }
    $seen[$c] = $true
    $r = Test-Interp $c
    if ($r) { $found = $r; break }
}

if (-not $found) {
    Bad "not found"
    Write-Host ""
    Write-Host "No Python 3.9+ found. Install one of:" -ForegroundColor Yellow
    Write-Host "  winget install -e --id Python.Python.3.12"
    Write-Host "  https://www.python.org/downloads/windows/"
    Write-Host ""
    Write-Host "Then re-run this script. Tip: tick 'Add python.exe to PATH' in the installer."
    exit 1
}
Ok ("{0}  ({1})" -f $found.Version, $found.Exe)
$PY = $found.Exe

# --------------------------------------------------------------------------
# 2. comtypes
# --------------------------------------------------------------------------
Step 2 "comtypes ..."
$hasComtypes = $false
try {
    & $PY -c "import comtypes" 2>$null
    if ($LASTEXITCODE -eq 0) { $hasComtypes = $true }
} catch { }

if ($hasComtypes -and -not $Force) {
    $ver = (& $PY -c "import comtypes;print(getattr(comtypes,'__version__','?'))" 2>$null)
    Ok ("present {0}" -f "$ver".Trim())
} else {
    Write-Host " installing ..." -NoNewline
    & $PY -m pip install --disable-pip-version-check --quiet --upgrade comtypes 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        & $PY -m ensurepip --upgrade 2>&1 | Out-Null
        & $PY -m pip install --disable-pip-version-check --quiet comtypes 2>&1 | Out-Null
    }
    & $PY -c "import comtypes" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Bad "install failed"
        Write-Host "  Run manually: `"$PY`" -m pip install comtypes" -ForegroundColor Yellow
        Write-Host "  If pip is blocked by a proxy/VPN, fix the network first."
        exit 2
    }
    Ok "installed"
}

# --------------------------------------------------------------------------
# 3. smoke test: can it enumerate windows?
# --------------------------------------------------------------------------
Step 3 "smoke test (window enumeration) ..."
try {
    $lines = & $PY -X utf8 $RunPy windows 2>&1
    $code = $LASTEXITCODE
} catch {
    $lines = @()
    $code = 1
}
if ($code -ne 0) {
    Bad "failed"
    ($lines | Select-Object -First 8) | ForEach-Object { Write-Host "  $_" -ForegroundColor DarkGray }
    exit 3
}
$n = ($lines | Where-Object { "$_".Trim() }).Count
Ok ("{0} windows visible" -f $n)

# --------------------------------------------------------------------------
# 4. optional end-to-end self test
# --------------------------------------------------------------------------
if ($SelfTest) {
    Step 4 "self test (native demo window) ..."
    Write-Host ""
    & $PY -X utf8 (Join-Path $PSScriptRoot "tests\selftest.py")
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Self test reported failures. UIA works but some actions are restricted." -ForegroundColor Yellow
    }
} else {
    Step 4 "self test ... skipped (-SelfTest to run)"
    Write-Host ""
}

Write-Host "DONE" -ForegroundColor Green
Write-Host ""
Write-Host ("PYTHON={0}" -f $PY)
Write-Host ("SKILL={0}" -f $Skill)
Write-Host ""
Write-Host "Use it:"
Write-Host ("  `"{0}`" `"{1}`" windows" -f $PY, $RunPy)
exit 0
