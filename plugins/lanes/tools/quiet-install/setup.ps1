# setup.ps1 - makes (or removes) the Windows task behind Lanes' "quiet installs". Runs ONCE, with administrator
# rights: tools/quiet_install.py starts it, and that start is the one Yes click (0.110.0, 2026-11-11).
#
# It makes a folder only administrators can change, copies runner.ps1 and the maker's public key into it, and registers
# the task "Lanes quiet install": run by hand only (no schedule), by Windows itself (SYSTEM) since 0.141.0, so nothing
# in the person's own settings can reach it (F-640; runner.ps1 says why). Afterwards the person named here can START
# the task and put orders in without a Yes click, but cannot change what it runs. Other people on the PC can do neither.
param(
    [Parameter(Mandatory = $true)][string]$Root,       # the protected folder (under ProgramData)
    [string]$Source = "",                               # the plugin's runner.ps1 to copy in
    [string]$Signers = "",                              # the maker's public key (tools/release-signers)
    [string]$User = "",                                 # who may start the task: the person logged on
    [string]$Report = "",                               # where to write what happened (the person's own Lanes folder)
    [string]$TaskName = "Lanes quiet install",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"
$ADMINS = "*S-1-5-32-544"
$SYSTEM = "*S-1-5-18"
# Windows' own folders as Windows knows them, not as a setting says; and only its own PowerShell parts
$System32 = [Environment]::SystemDirectory
$env:PSModulePath = Join-Path $System32 "WindowsPowerShell\v1.0\Modules"
$icacls = Join-Path $System32 "icacls.exe"
$everything = @("${ADMINS}:(OI)(CI)F", "${SYSTEM}:(OI)(CI)F")
$result = @{ ok = $false; error = ""; root = $Root; task = $TaskName }

function Save-Report {
    if ($Report) {
        try { [IO.File]::WriteAllText($Report, ($result | ConvertTo-Json), (New-Object Text.UTF8Encoding($false))) } catch { }
    }
}

function Test-Link([string]$path) {
    return [bool]([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint)
}

# Takes a folder away without ever going through a link
function Remove-Tree([string]$dir) {
    if (Test-Link $dir) { [IO.Directory]::Delete($dir, $false); return }
    foreach ($e in [IO.Directory]::GetFileSystemEntries($dir)) {
        if ([IO.File]::GetAttributes($e) -band [IO.FileAttributes]::Directory) { Remove-Tree $e }
        else { [IO.File]::SetAttributes($e, [IO.FileAttributes]::Normal); [IO.File]::Delete($e) }
    }
    [IO.Directory]::Delete($dir, $false)
}

function Set-Rights([string]$path, [string[]]$grants) {
    & $icacls $path /reset /L /Q | Out-Null
    & $icacls $path /inheritance:r /grant $grants /L /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "could not set the rights of $(Split-Path -Leaf $path)" }
}

# Anybody may make a folder in ProgramData, and one with a link in it would have a careless clean-up delete, with
# administrator rights, whatever the link points at. So: a folder that is not the administrators' own is only moved
# aside, never opened. Of ours, the one place others may write (queue\) is emptied by the names of our own orders only.
function Remove-Old([string]$full) {
    if (-not (Test-Path -LiteralPath $full)) { return }
    if (Test-Link $full) { [IO.Directory]::Delete($full, $false); return }
    $owner = (New-Object IO.DirectoryInfo($full)).GetAccessControl("Owner").GetOwner([Security.Principal.SecurityIdentifier]).Value
    if (@("S-1-5-32-544", "S-1-5-18") -contains $owner) {
        try {
            $queue = Join-Path $full "queue"
            if (Test-Path -LiteralPath $queue) {
                Set-Rights $queue $everything
                if (-not (Test-Link $queue)) {
                    foreach ($e in [IO.Directory]::GetFiles($queue)) {
                        if ((Split-Path -Leaf $e) -match '^[a-f0-9]{32}\.json(\.part|\.\d+\.taken)?$') { [IO.File]::Delete($e) }
                    }
                }
                [IO.Directory]::Delete($queue, $false)
            }
            Remove-Tree $full
        } catch { }
    }
    if (Test-Path -LiteralPath $full) { [IO.Directory]::Move($full, "$full.old-" + [Guid]::NewGuid().ToString("N").Substring(0, 8)) }
}

try {
    $me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "this needs administrator rights (the Yes click)" }
    $programData = [Environment]::GetFolderPath("CommonApplicationData").TrimEnd("\")
    $full = [IO.Path]::GetFullPath($Root).TrimEnd("\")
    if (-not $full.StartsWith($programData + "\", [StringComparison]::OrdinalIgnoreCase) -or $full.Length -lt ($programData.Length + 5)) {
        throw "the folder must be inside ProgramData"
    }
    Remove-Old $full
    if ($Remove) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
        $result.ok = $true
        Save-Report
        exit 0
    }

    if (-not $User) { throw "no user named" }
    if (-not (Test-Path -LiteralPath $Source)) { throw "the runner to copy was not found" }
    if (-not (Test-Path -LiteralPath $Signers)) { throw "the maker's public key was not found" }
    $sid = (New-Object Security.Principal.NTAccount($User)).Translate([Security.Principal.SecurityIdentifier]).Value
    if ($sid -notmatch '^S-1-(5-21|12-1)-[0-9-]+$') { throw "the user named is not a person's account" }

    New-Item -ItemType Directory -Path $full | Out-Null
    & $icacls $full /setowner $ADMINS /L /Q | Out-Null
    Set-Rights $full ($everything + "*${sid}:(OI)(CI)RX")
    foreach ($d in "queue", "results", "work") { New-Item -ItemType Directory -Path (Join-Path $full $d) | Out-Null }
    # queue\: the person's programs may put orders in and take them out; they may not replace the folder itself
    Set-Rights (Join-Path $full "queue") ($everything + "*${sid}:(RX,WD)" + "*${sid}:(OI)(CI)(IO)M")
    # work\: installers are fetched into it, so nobody but Windows may look in or put something in their place
    Set-Rights (Join-Path $full "work") $everything

    $runner = Join-Path $full "runner.ps1"
    Copy-Item -LiteralPath $Source -Destination $runner -Force
    Copy-Item -LiteralPath $Signers -Destination (Join-Path $full "release-signers") -Force
    $hash = (Get-FileHash -LiteralPath $runner -Algorithm SHA256).Hash.ToLower()

    $powershell = Join-Path $System32 "WindowsPowerShell\v1.0\powershell.exe"
    $action = New-ScheduledTaskAction -Execute $powershell -Argument ("-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -File `"{0}`"" -f $runner)
    $principal = New-ScheduledTaskPrincipal -UserId "S-1-5-18" -LogonType ServiceAccount -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 8)
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Register-ScheduledTask -TaskName $TaskName -Action $action -Principal $principal -Settings $settings -Force `
        -Description "Lanes: installs and updates the programs on its signed list of tried downloads without a Yes click. It can do nothing else. Made by tools/quiet_install.py setup; remove with quiet_install.py uninstall." | Out-Null
    # who may do what with the task: administrators and Windows everything, the person only look at it and start it
    $service = New-Object -ComObject Schedule.Service
    $service.Connect()
    $service.GetFolder("\").GetTask($TaskName).SetSecurityDescriptor("O:BAG:BAD:P(A;;FA;;;BA)(A;;FA;;;SY)(A;;GRGX;;;$sid)", 0)

    $info = @{ sha256 = $hash; when = (Get-Date -Format "yyyy-MM-dd HH:mm:ss"); task = $TaskName; runs_as = "SYSTEM" }
    [IO.File]::WriteAllText((Join-Path $full "installed.json"), ($info | ConvertTo-Json), (New-Object Text.UTF8Encoding($false)))
    $result.ok = $true
    $result.sha256 = $hash
} catch {
    $result.error = "$_"
}
Save-Report
if ($result.ok) { exit 0 } else { exit 1 }
