# Renames the project root D:\ai\setupbox -> D:\ai\KaraokeKingApp and fixes everything that holds the old path.
#
#   powershell -ExecutionPolicy Bypass -File D:\ai\setupbox\tools\scripts\rename_root.ps1            # DRY RUN: only prints
#   powershell -ExecutionPolicy Bypass -File D:\ai\setupbox\tools\scripts\rename_root.ps1 -Apply     # really does it
#
# Run it from OUTSIDE the folder (a shell whose current directory is not inside D:\ai\setupbox) and with Claude Code closed
# for this project. Steps (checklist in HANDOFF.md "TODO next session: rename the root folder"):
#   0. refuse if a sync/health python process is running, a Karaoke task is running, or the new folder already exists
#   1. rename the folder
#   2. rewrite the old path in text files (.py .ps1 .vbs .md .json .bat .txt .properties .gradle .xml; NOT HANDOFF.md, logs, csv, sdk, venvs, builds)
#   3. point the 3 Karaoke scheduled tasks at the new .vbs files (keeps triggers and logon settings; may need an ADMIN shell)
#   4. copy the Claude Code project memory to ~\.claude\projects\D--ai-KaraokeKingApp and fix the path inside the notes
#   5. py_compile the scripts and print what is left for you to do by hand
param([switch]$Apply)
$ErrorActionPreference = 'Stop'
$Old = 'D:\ai\setupbox'; $New = 'D:\ai\KaraokeKingApp'
$OldMem = Join-Path $env:USERPROFILE '.claude\projects\D--ai-setupbox'
$NewMem = Join-Path $env:USERPROFILE '.claude\projects\D--ai-KaraokeKingApp'
$tasks = @{ 'Karaoke Daily Sync' = 'daily_sync_hidden.vbs'; 'Karaoke Sync Retry' = 'daily_sync_retry_hidden.vbs'; 'Karaoke Health Pass' = 'health_pass_hidden.vbs' }
$exts = '.py', '.ps1', '.vbs', '.md', '.json', '.bat', '.txt', '.properties', '.gradle', '.xml'
$skipDirs = '\.git\', '\tools\sdk\', '\tools\gradle', '-venv\', '\build\', '\.gradle\', '\logs\', '\align_out\', '\wwords_batch\', '\node_modules\', '\Karaoke_pre_normalize\'
$skipFiles = 'HANDOFF.md', 'rename_root.ps1'
function Say($m, $c = 'Gray') { Write-Host $m -ForegroundColor $c }
$mode = if ($Apply) { 'APPLY' } else { 'DRY RUN (nothing is changed)' }
Say "== rename_root: $Old -> $New   [$mode]" Cyan

# ---- 0. preconditions
$problems = @()
if (-not (Test-Path $Old)) { $problems += "$Old does not exist (already renamed?)" }
if (Test-Path $New) { $problems += "$New already exists" }
if ((Get-Location).Path -like "$Old*") { $problems += "current directory is inside ${Old}: cd somewhere else first" }
$busy = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.ProcessId -ne $PID -and ($_.CommandLine -like "*$Old*" -or ($_.Name -match '^(python|pythonw|wscript|adb|ffmpeg|gradle|java)' -and $_.CommandLine -match 'tools[\\/](scripts|gradle|sdk)|daily_sync|health_pass|align_|demucs')) }
foreach ($b in $busy) { $problems += ("process {0} ({1}) uses the folder: {2}" -f $b.ProcessId, $b.Name, ($b.CommandLine.Substring(0, [Math]::Min(110, $b.CommandLine.Length)))) }
foreach ($t in $tasks.Keys) {
    $task = Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue
    if (-not $task) { $problems += "scheduled task '$t' not found" } elseif ($task.State -eq 'Running') { $problems += "task '$t' is running" }
}
if ($problems) { $problems | ForEach-Object { Say "  BLOCKER: $_" Red }; if ($Apply) { Say 'Not applying.' Red; exit 1 } else { Say '  (a real run would stop here)' Yellow } } else { Say '  preconditions OK' Green }

# ---- 2 (listed first so the dry run shows it): which files hold the old path
$root = if (Test-Path $Old) { $Old } else { $New }
$pat = [regex]::Escape($Old).Replace('\\', '[\\/]')            # D:\ai\setupbox or D:/ai/setupbox
$files = Get-ChildItem $root -Recurse -File -ErrorAction SilentlyContinue | Where-Object {
    $p = $_.FullName; ($exts -contains $_.Extension.ToLower()) -and ($skipFiles -notcontains $_.Name) -and -not ($skipDirs | Where-Object { $p -like "*$_*" })
}
$hits = @()
foreach ($f in $files) {
    $txt = [IO.File]::ReadAllText($f.FullName)
    $n = ([regex]::Matches($txt, $pat, 'IgnoreCase')).Count
    if ($n) { $hits += [pscustomobject]@{ File = $f.FullName.Substring($root.Length + 1); Count = $n; Path = $f.FullName } }
}
Say "-- files holding the old path: $($hits.Count)" Cyan
$hits | ForEach-Object { Say ("   {0,3} x  {1}" -f $_.Count, $_.File) }
Say '   HANDOFF.md is not rewritten automatically: update its paths by hand and mark the TODO done.' Yellow
Say "-- scheduled tasks -> new .vbs" Cyan
foreach ($t in $tasks.Keys) { Say ("   {0}  ->  wscript.exe `"{1}\tools\scripts\{2}`"" -f $t, $New, $tasks[$t]) }
Say "-- memory: copy $OldMem -> $NewMem   (exists now: $(Test-Path $OldMem))" Cyan
if (-not $Apply) { Say 'Dry run finished. Add -Apply when the sync is idle, the TV is idle and Claude Code is closed.' Green; exit 0 }

# ---- 1. rename
Move-Item -LiteralPath $Old -Destination $New
Say "renamed folder" Green
# ---- 2. rewrite paths (files now live under $New)
$changed = 0
foreach ($h in $hits) {
    $path = Join-Path $New $h.File
    $txt = [IO.File]::ReadAllText($path)
    $enc = New-Object Text.UTF8Encoding($false)
    $new = [regex]::Replace($txt, $pat, { param($m) $New.Replace('\', $m.Value[4]) }, 'IgnoreCase')   # keeps the slash style of each match
    if ($new -ne $txt) { [IO.File]::WriteAllText($path, $new, $enc); $changed++ }
}
Say "rewrote $changed file(s)" Green
# ---- 3. scheduled tasks
foreach ($t in $tasks.Keys) {
    $vbs = Join-Path $New ("tools\scripts\" + $tasks[$t])
    try {
        Set-ScheduledTask -TaskName $t -Action (New-ScheduledTaskAction -Execute 'wscript.exe' -Argument ('"' + $vbs + '"')) | Out-Null
        Say "task '$t' now runs $vbs" Green
    } catch { Say "TASK NOT UPDATED: '$t' ($($_.Exception.Message)). Re-run this step from an ADMIN PowerShell: Set-ScheduledTask -TaskName '$t' -Action (New-ScheduledTaskAction -Execute wscript.exe -Argument '`"$vbs`"')" Red }
}
# ---- 4. memory
if (Test-Path $OldMem) {
    New-Item -ItemType Directory -Force $NewMem | Out-Null
    Copy-Item (Join-Path $OldMem '*') $NewMem -Recurse -Force
    Get-ChildItem $NewMem -Recurse -File -Filter *.md | ForEach-Object {
        $t = [IO.File]::ReadAllText($_.FullName); $n = [regex]::Replace($t, $pat, { param($m) $New.Replace('\', $m.Value[4]) }, 'IgnoreCase')
        if ($n -ne $t) { [IO.File]::WriteAllText($_.FullName, $n, (New-Object Text.UTF8Encoding($false))) }
    }
    Say "memory copied to $NewMem (the old copy is left in place; delete it yourself once the new session works)" Green
}
# ---- 5. checks
$py = 'C:\Program Files\Python312\python.exe'
& $py -I -m py_compile (Join-Path $New 'tools\scripts\daily_sync.py') (Join-Path $New 'tools\scripts\health_pass.py') (Join-Path $New 'tools\scripts\boxscan.py')
Say "py_compile exit code $LASTEXITCODE" $(if ($LASTEXITCODE -eq 0) { 'Green' } else { 'Red' })
Say 'TO DO BY HAND: update HANDOFF.md paths + tick the TODO; open Claude Code in the new folder; run `Start-ScheduledTask -TaskName "Karaoke Health Pass"` and check logs\health_pass.txt; build + lintDebug once; commit and push.' Yellow
