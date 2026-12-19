# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
# Link the ui-agent skill into every agent's skills directory on this machine.
# ASCII-only on purpose (Windows PowerShell 5.1 mis-decodes UTF-8 without BOM).
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File "<SKILL>\scripts\install.ps1"
#   ... -Targets workbuddy,opencode,claude,codex
#   ... -Extra "D:\some\agent\skills"
#   ... -Copy        copy files instead of creating a junction
#   ... -Remove      unlink (never deletes the source skill)
#   ... -Force       relink even if a link already exists
#
# A junction means every agent reads the SAME files: edit once, all agents see it.
# Copy mode is for agents that refuse to follow junctions.

[CmdletBinding()]
param(
    [string[]]$Targets = @("workbuddy", "opencode", "claude", "codex", "cursor", "trae", "antigravity", "antigravity-cli", "codebuddy", "copilot", "agents"),
    [string[]]$Extra = @(),
    [switch]$Copy,
    [switch]$Remove,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$Skill = Split-Path -Parent $PSScriptRoot
$Name = "ui-agent"

$home_ = $env:USERPROFILE
$known = [ordered]@{
    workbuddy = @{ Root = (Join-Path $home_ ".workbuddy\skills");        Parent = (Join-Path $home_ ".workbuddy") }
    opencode  = @{ Root = (Join-Path $home_ ".config\opencode\skills");  Parent = (Join-Path $home_ ".config\opencode") }
    claude    = @{ Root = (Join-Path $home_ ".claude\skills");           Parent = (Join-Path $home_ ".claude") }
    codex     = @{ Root = (Join-Path $home_ ".codex\skills");            Parent = (Join-Path $home_ ".codex") }
    cursor    = @{ Root = (Join-Path $home_ ".cursor\skills");           Parent = (Join-Path $home_ ".cursor") }
    trae      = @{ Root = (Join-Path $home_ ".trae-cn\skills");          Parent = (Join-Path $home_ ".trae-cn") }
    # Google Antigravity (App/IDE/CLI share this global dir; CLI also scans antigravity-cli/skills)
    antigravity = @{ Root = (Join-Path $home_ ".gemini\config\skills");  Parent = (Join-Path $home_ ".gemini") }
    codebuddy = @{ Root = (Join-Path $home_ ".codebuddy\skills"); Parent = (Join-Path $home_ ".codebuddy") }
    copilot = @{ Root = (Join-Path $home_ ".copilot\skills"); Parent = (Join-Path $home_ ".copilot") }
    agents = @{ Root = (Join-Path $home_ ".agents\skills"); Parent = (Join-Path $home_ ".agents") }
    "antigravity-cli" = @{ Root = (Join-Path $home_ ".gemini\antigravity-cli\skills"); Parent = (Join-Path $home_ ".gemini\antigravity-cli") }
}

$roots = New-Object System.Collections.Generic.List[string]
# powershell -File passes "a,b,c" as ONE string, so split again
$flatTargets = New-Object System.Collections.Generic.List[string]
foreach ($t in $Targets) { foreach ($p in ("$t" -split ",")) { if ("$p".Trim()) { $flatTargets.Add("$p".Trim()) } } }
foreach ($t in $flatTargets) {
    $key = "$t".ToLower()
    if ($known.Contains($key)) {
        $roots.Add($known[$key].Root)
    } else {
        Write-Host ("  ! unknown target '{0}' (known: {1})" -f $t, ($known.Keys -join ", ")) -ForegroundColor Yellow
    }
}
foreach ($e in $Extra) { foreach ($p in ("$e" -split ",")) { if ("$p".Trim()) { $roots.Add("$p".Trim()) } } }

if ($roots.Count -eq 0) { Write-Host "Nothing to do."; exit 1 }

Write-Host ""
Write-Host ("source : {0}" -f $Skill) -ForegroundColor Cyan
Write-Host ("mode   : {0}" -f $(if ($Remove) { "unlink" } elseif ($Copy) { "copy" } else { "junction" })) -ForegroundColor Cyan
Write-Host ""

$done = 0; $skipped = 0; $failed = 0

foreach ($root in $roots) {
    Write-Host ("[{0}]" -f $root)
    $link = Join-Path $root $Name

    if (-not (Test-Path -LiteralPath $root)) {
        $parent = Split-Path -Parent $root
        if ($Remove) {
            Write-Host "  no skills dir, nothing to unlink" -ForegroundColor DarkGray
            $skipped++; continue
        }
        if (-not (Test-Path -LiteralPath $parent)) {
            Write-Host ("  skipped: host not installed (no {0})" -f $parent) -ForegroundColor DarkGray
            $skipped++; continue
        }
        New-Item -ItemType Directory -Path $root -Force | Out-Null
        Write-Host "  created skills dir" -ForegroundColor DarkGray
    }

    $exists = Test-Path -LiteralPath $link

    # the skill may already live inside this very directory (that is the usual case
    # for the WorkBuddy target) - never link or delete the source itself
    if ([System.IO.Path]::GetFullPath($link) -ieq [System.IO.Path]::GetFullPath($Skill)) {
        Write-Host "  this IS the source skill, nothing to do" -ForegroundColor DarkGray
        $skipped++; continue
    }

    if ($Remove) {
        if (-not $exists) { Write-Host "  not linked" -ForegroundColor DarkGray; $skipped++; continue }
        $it = Get-Item -LiteralPath $link -Force
        if ($it.LinkType -in @("Junction", "SymbolicLink")) {
            # Directory.Delete(path, false) removes the link only, never the target contents
            [System.IO.Directory]::Delete($link, $false)
            Write-Host "  unlinked" -ForegroundColor Green
            $done++
        } elseif ($it.PSIsContainer -and $Copy) {
            Write-Host "  left alone: it is a real directory copy, delete it yourself if you want it gone" -ForegroundColor Yellow
            $skipped++
        } else {
            Write-Host "  left alone: real directory, not a link" -ForegroundColor Yellow
            $skipped++
        }
        continue
    }

    if ($exists) {
        $it = Get-Item -LiteralPath $link -Force
        $isLink = $it.LinkType -in @("Junction", "SymbolicLink")
        if ($isLink) {
            $cur = if ($it.Target) { "$($it.Target)" } else { "" }
            if (-not $Force) {
                if ($cur -eq $Skill) {
                    Write-Host "  already linked to this skill" -ForegroundColor Green
                } else {
                    Write-Host "  skipped: existing link to $cur (use -Force to replace)" -ForegroundColor Yellow
                }
                $skipped++; continue
            }
            [System.IO.Directory]::Delete($link, $false)
            Write-Host "  relinking (was: $cur)" -ForegroundColor DarkGray
        } elseif ($Force -and $Copy) {
            Write-Host "  real directory exists; use -Remove first, refusing to overwrite" -ForegroundColor Yellow
            $failed++; continue
        } else {
            Write-Host "  skipped: real directory already present (use -Force -Copy to replace manually)" -ForegroundColor Yellow
            $skipped++; continue
        }
    }

    if ($Copy) {
        try {
            Copy-Item -LiteralPath $Skill -Destination $link -Recurse -Force
            Write-Host "  copied" -ForegroundColor Green
            $done++
        } catch {
            Write-Host ("  copy failed: {0}" -f $_.Exception.Message) -ForegroundColor Red
            $failed++
        }
    } else {
        try {
            New-Item -ItemType Junction -Path $link -Target $Skill -ErrorAction Stop | Out-Null
            Write-Host "  linked (junction)" -ForegroundColor Green
            $done++
        } catch {
            Write-Host ("  junction failed ({0}); falling back to copy" -f $_.Exception.Message) -ForegroundColor Yellow
            try {
                Copy-Item -LiteralPath $Skill -Destination $link -Recurse -Force
                Write-Host "  copied" -ForegroundColor Green
                $done++
            } catch {
                Write-Host ("  copy failed too: {0}" -f $_.Exception.Message) -ForegroundColor Red
                $failed++
            }
        }
    }
}

Write-Host ""
Write-Host ("done: {0}  skipped: {1}  failed: {2}" -f $done, $skipped, $failed) -ForegroundColor $(if ($failed) { "Red" } else { "Green" })
if ($Remove -eq $false -and $failed -eq 0) {
    Write-Host ""
    Write-Host "Next: start a NEW session in that agent so it picks up the skill."
    Write-Host ("Quick check: python `"{0}\scripts\run.py`" windows" -f $Skill)
}
exit $(if ($failed) { 1 } else { 0 })
