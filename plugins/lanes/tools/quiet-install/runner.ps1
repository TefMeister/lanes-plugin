# runner.ps1 - the part of Lanes' "quiet installs" that runs with administrator rights (0.110.0, 2026-11-11; made safe
# against the person's own programs in 0.141.0, 2026-12-25).
#
# A Windows task ("Lanes quiet install", made once by setup.ps1 with one Yes click) runs the COPY of this file that
# sits in a folder only administrators can change. tools/quiet_install.py puts a small order into queue\ and starts
# the task; this file reads the orders, installs or updates the named programs with the Windows package installer
# (winget) and writes one answer per order into results\.
#
# WHAT IT WILL DO, AND NOTHING ELSE
#   "install" or "upgrade" one program that stands on Lanes' list of tried downloads, marked there as a program for the
#   whole PC, at exactly the version on that list. The list is only believed when it carries the signature of the maker
#   of Lanes, checked HERE against the key in this protected folder; an older list than the last one is not taken.
#   Whatever an order says, the command line is built here. Any program of the person may put an order in, so an order
#   is never trusted: the worst it can do is have one of those programs installed at that version.
# WHY IT RUNS AS WINDOWS ITSELF (SYSTEM), NOT AS THE PERSON (F-640): a task with the person's name and the highest
#   rights starts with the person's own settings, and any program of theirs can put something in there that is then
#   loaded with administrator rights. SYSTEM has settings of its own, which only administrators can change. So a
#   program that installs for one person only is not done here; quiet_install.py does it as that person.
# The two Test* parameters exist for the test suite and are refused when this runs with administrator rights.
param([string]$TestRoot = "", [string]$TestWinget = "")

$ErrorActionPreference = "Stop"
$MaxRequestBytes = 2097152
$MaxItems = 40
$PerPackageMinutes = 30
$SignatureSeconds = 30
$KeepResultsDays = 7
$TailChars = 600            # how much of the installer's last words goes into the answer
$MsPerMinute = 60000
$MaxRounds = 50             # how often the queue is looked at again in one run (orders that arrived meanwhile)
$NamePattern = '^[a-f0-9]{32}\.json$'
$VersionPattern = '^[A-Za-z0-9][A-Za-z0-9.+_-]{0,39}$'
$IdPattern = '^[A-Za-z0-9][A-Za-z0-9.+_-]{1,99}$'
$Signer = "lanes-release"
$ListHead = "lanes-release 1"
$ListPath = "plugins/lanes/tools/known-good.json"

# Windows' own folders come from Windows, never from a setting somebody could have changed; programs and PowerShell's
# own parts are only taken from there.
$System32 = [Environment]::SystemDirectory
$Windows = Split-Path -Parent $System32
$Programs = [Environment]::GetFolderPath("ProgramFiles")
$env:PSModulePath = Join-Path $System32 "WindowsPowerShell\v1.0\Modules"
$env:PATH = "$System32;$Windows;$System32\Wbem;$System32\WindowsPowerShell\v1.0"

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$elevated = (New-Object Security.Principal.WindowsPrincipal($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($elevated -and ($TestRoot -or $TestWinget)) { exit 3 }
if (-not $TestRoot -and -not $identity.IsSystem) { exit 4 }

$Root = $PSScriptRoot
if ($TestRoot) { $Root = $TestRoot }
$Queue = Join-Path $Root "queue"
$Results = Join-Path $Root "results"
$Work = Join-Path $Root "work"          # only SYSTEM and administrators can open it: installers are fetched into it
$Log = Join-Path $Root "runner.log"
$Accepted = Join-Path $Root "accepted-list.json"

function Write-Log([string]$text) {
    $text = $text -replace '[\x00-\x1f]', ' '
    if ($text.Length -gt $TailChars) { $text = $text.Substring(0, $TailChars) }
    try { Add-Content -LiteralPath $Log -Value ("{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $text) -Encoding UTF8 } catch { }
}

function Test-Link([string]$path) {
    return [bool]([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint)
}

function Find-Winget {
    if ($TestWinget) { return $TestWinget }
    $found = Get-ChildItem -LiteralPath (Join-Path $Programs "WindowsApps") -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^Microsoft\.DesktopAppInstaller_([0-9.]+)_(x64|arm64)__8wekyb3d8bbwe$' } |
        Sort-Object { [version]([regex]::Match($_.Name, '_([0-9.]+)_').Groups[1].Value) } -Descending
    foreach ($f in $found) {
        $exe = Join-Path $f.FullName "winget.exe"
        if (Test-Path -LiteralPath $exe) { return $exe }
    }
    return ""
}

function Find-KeyTool {
    foreach ($p in (Join-Path $System32 "OpenSSH\ssh-keygen.exe"), (Join-Path $Programs "Git\usr\bin\ssh-keygen.exe")) {
        if (Test-Path -LiteralPath $p) { return $p }
    }
    return ""
}

function Get-Sha([byte[]]$bytes) {
    $h = [Security.Cryptography.SHA256]::Create()
    try { return (($h.ComputeHash($bytes) | ForEach-Object { $_.ToString("x2") }) -join "") } finally { $h.Dispose() }
}

# Is this the maker's list? The order brings three texts: the list, the list of all files of that Lanes version with
# their fingerprints, and the signature under it. Hands back @{ version; entries } or a line that says why not.
function Read-Proof($proof) {
    $tool = Find-KeyTool
    if (-not $tool) { return "no ssh-keygen on this PC to check the signature with" }
    $signers = Join-Path $Root "release-signers"
    if (-not (Test-Path -LiteralPath $signers)) { return "the maker's key is not in the protected folder" }
    $list = [Convert]::FromBase64String([string]$proof.list)
    $manifest = [Convert]::FromBase64String([string]$proof.manifest)
    $id = [Guid]::NewGuid().ToString("N")
    $m = Join-Path $Work "$id.manifest"
    $s = Join-Path $Work "$id.sig"
    $o = Join-Path $Work "$id.out"
    try {
        [IO.File]::WriteAllBytes($m, $manifest)
        [IO.File]::WriteAllBytes($s, [Convert]::FromBase64String([string]$proof.sig))
        $p = Start-Process -FilePath $tool -NoNewWindow -PassThru -RedirectStandardInput $m -RedirectStandardOutput $o -RedirectStandardError "$o.err" -ArgumentList @(
            "-Y", "verify", "-f", "`"$signers`"", "-I", $Signer, "-n", $Signer, "-s", "`"$s`"")
        $null = $p.Handle
        if (-not $p.WaitForExit($SignatureSeconds * 1000)) { try { $p.Kill() } catch { }; return "the signature check did not end" }
        $p.WaitForExit()
        if ($p.ExitCode -ne 0) { return "the list is not signed by the maker of Lanes" }
    } finally {
        Remove-Item -LiteralPath $m, $s, $o, "$o.err" -Force -ErrorAction SilentlyContinue
    }
    $lines = [Text.Encoding]::UTF8.GetString($manifest) -split "`n"
    if ($lines.Count -lt 3 -or $lines[0] -cne $ListHead -or $lines[1] -notmatch '^version (\d+\.\d+\.\d+)$') { return "the signed text is not one of ours" }
    $version = $Matches[1]
    $rows = @($lines | Where-Object { $_.EndsWith("  $ListPath", [StringComparison]::Ordinal) })
    if ($rows.Count -ne 1 -or $rows[0].Substring(0, 64) -cne (Get-Sha $list)) { return "the list is not the one that was signed" }
    $entries = @(([Text.Encoding]::UTF8.GetString($list) | ConvertFrom-Json).entries | Where-Object {
        $_.kind -ceq "winget" -and $_.pc_wide -eq $true -and -not $_.bad -and
        ([string]$_.source) -match $IdPattern -and ([string]$_.version) -match $VersionPattern } |
        ForEach-Object { @{ source = [string]$_.source; version = [string]$_.version } })
    return @{ version = $version; entries = $entries }
}

# the newest list this PC has seen counts; an older one with a good signature does not bring old versions back
function Get-List($proof, [ref]$why) {
    $have = $null
    if (Test-Path -LiteralPath $Accepted) {
        $have = Get-Content -LiteralPath $Accepted -Raw -Encoding UTF8 | ConvertFrom-Json
    }
    if (-not $proof) { return $have }
    $new = $null
    try { $new = Read-Proof $proof } catch { $new = "the list could not be read" }
    if ($new -is [string]) { $why.Value = $new; return $have }
    if ($have -and ([version]$new.version) -lt ([version]$have.version)) { return $have }
    $text = @{ version = $new.version; entries = @($new.entries) } | ConvertTo-Json -Depth 5
    [IO.File]::WriteAllText("$Accepted.tmp", $text, (New-Object Text.UTF8Encoding($false)))
    Move-Item -LiteralPath "$Accepted.tmp" -Destination $Accepted -Force
    return ($text | ConvertFrom-Json)
}

function Invoke-One($winget, $item, $list, [string]$why) {
    $answer = @{ package = [string]$item.package; action = [string]$item.action; status = "refused"; exit = $null; tail = "" }
    $answer.version = [string]$item.version
    if (@("install", "upgrade") -cnotcontains $answer.action) { $answer.tail = "only install and upgrade are done"; return $answer }
    if (-not $list) { $answer.tail = "no list of tried downloads with a good signature: $why"; return $answer }
    $e = @($list.entries | Where-Object { $_.source -ieq $answer.package }) | Select-Object -First 1
    if (-not $e) { $answer.tail = "not a whole-PC program on the signed list of tried downloads"; return $answer }
    if ($answer.version -cne $e.version) { $answer.tail = "the signed list names version $($e.version)"; return $answer }
    $words = @($answer.action, "--id", $e.source, "--exact", "--version", $e.version, "--source", "winget", "--scope", "machine",
              "--silent", "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity")
    $out = Join-Path $Work ([Guid]::NewGuid().ToString("N") + ".out")
    $err = "$out.err"
    try {
        $p = Start-Process -FilePath $winget -ArgumentList $words -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
        $null = $p.Handle                       # keeps the exit code readable after the wait (Windows PowerShell 5.1)
        if (-not $p.WaitForExit($PerPackageMinutes * $MsPerMinute)) {
            & (Join-Path $System32 "taskkill.exe") /T /F /PID $p.Id 2>$null | Out-Null
            $answer.status = "timeout"
            $answer.tail = "stopped after $PerPackageMinutes minutes"
            return $answer
        }
        $p.WaitForExit()
        $answer.exit = $p.ExitCode
        $text = @(Get-Content -LiteralPath $out -Encoding UTF8 -ErrorAction SilentlyContinue) + @(Get-Content -LiteralPath $err -Encoding UTF8 -ErrorAction SilentlyContinue)
        $lines = @($text | Where-Object { $_ -and ($_ -match '[A-Za-z0-9]{3}') -and ($_ -notmatch '[^\x00-\x7F]{3}') })
        $answer.tail = (($lines | Select-Object -Last 4) -join " | ")
        if ($answer.tail.Length -gt $TailChars) { $answer.tail = $answer.tail.Substring($answer.tail.Length - $TailChars) }
        $answer.status = "ran"
    } catch {
        $answer.status = "error"
        $answer.tail = "$_"
    } finally {
        Remove-Item -LiteralPath $out, $err -Force -ErrorAction SilentlyContinue
    }
    return $answer
}

foreach ($d in $Queue, $Results, $Work) {
    if (-not (Test-Path -LiteralPath $d -PathType Container)) { exit 2 }
    if (Test-Link $d) { Write-Log "$d is a link to somewhere else: nothing done"; exit 5 }
}
$env:TEMP = $Work
$env:TMP = $Work
# An order is claimed by renaming it to <id>.json.<pid>.taken before it is read: two runners started together (the
# one still looking at the queue and the one started for a new order) both did the same order, and the second
# one's answer could replace the first's (F-102, 2026-11-11). A claim whose runner is gone goes back in the queue.
Get-ChildItem -LiteralPath $Queue -File -Filter "*.taken" -ErrorAction SilentlyContinue | ForEach-Object {
    if ($_.Name -match '^([a-f0-9]{32}\.json)\.(\d+)\.taken$' -and -not (Get-Process -Id ([int]$Matches[2]) -ErrorAction SilentlyContinue)) {
        Move-Item -LiteralPath $_.FullName -Destination (Join-Path $Queue $Matches[1]) -ErrorAction SilentlyContinue
    }
}
Get-ChildItem -LiteralPath $Results -File -ErrorAction SilentlyContinue |
    Where-Object { $_.LastWriteTimeUtc -lt (Get-Date).ToUniversalTime().AddDays(-$KeepResultsDays) } |
    Remove-Item -Force -ErrorAction SilentlyContinue
$winget = Find-Winget
$wingetVersion = ""
if ($winget) { try { $wingetVersion = (& $winget --version 2>$null | Select-Object -First 1) } catch { } }

for ($round = 0; $round -lt $MaxRounds; $round++) {
    $files = @(Get-ChildItem -LiteralPath $Queue -File -Filter "*.json" -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match $NamePattern -and -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) } |
        Sort-Object LastWriteTimeUtc)
    if ($files.Count -eq 0) { break }
    foreach ($f in $files) {
        $claim = Join-Path $Queue ("{0}.{1}.taken" -f $f.Name, $PID)
        try { Move-Item -LiteralPath $f.FullName -Destination $claim -ErrorAction Stop } catch { continue }   # another runner has it
        $result = @{ id = $f.BaseName; elevated = $elevated; as_windows = $identity.IsSystem; winget = [string]$wingetVersion; items = @(); error = ""; list = "" }
        try {
            if (Test-Link $claim) { throw "a link is not an order" }
            if ((Get-Item -LiteralPath $claim).Length -gt $MaxRequestBytes) { throw "the request is too large" }
            $req = $null
            try { $req = Get-Content -LiteralPath $claim -Raw -Encoding UTF8 | ConvertFrom-Json } catch { throw "the order could not be read" }
            $items = @($req.items | Where-Object { $_ })
            if ($items.Count -gt $MaxItems) { throw "more than $MaxItems packages in one request" }
            $why = "none came with the order"
            $list = Get-List $req.proof ([ref]$why)
            if ($list) { $result.list = [string]$list.version }
            if ($items.Count -gt 0 -and -not $winget) { throw "winget was not found in its install folder" }
            foreach ($item in $items) {
                $one = Invoke-One $winget $item $list $why
                Write-Log ("{0} {1} {2} -> {3} {4}" -f $one.action, $one.package, $one.version, $one.status, $one.exit)
                $result.items += $one
            }
        } catch {
            $result.error = "$_"
            Write-Log ("order {0}: {1}" -f $f.BaseName, $_)
        }
        $result.done = (Get-Date -Format "yyyy-MM-dd HH:mm:ss")
        $target = Join-Path $Results $f.Name
        $tmp = "$target.tmp"
        [IO.File]::WriteAllText($tmp, ($result | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $tmp -Destination $target -Force
        Remove-Item -LiteralPath $claim -Force -ErrorAction SilentlyContinue
    }
}
