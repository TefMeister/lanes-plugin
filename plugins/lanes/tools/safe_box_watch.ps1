# safe_box_watch.ps1 - runs INSIDE the Windows Sandbox that safe_box.py opens. Nothing here runs on the person's own Windows.
# It notes the state of the throwaway Windows, starts the thing to try, waits, notes the state again and writes both to
# C:\box\out (the one folder the Sandbox may write to). safe_box.py compares the two on the outside, then closes the Sandbox
# its own way (wsb stop). It is started by `wsb exec ... -r System`: as Windows itself, with no desktop and no window.
$ErrorActionPreference = 'Continue'
$out = 'C:\box\out'
$job = Get-Content 'C:\box\kit\job.json' -Raw | ConvertFrom-Json
$watchers = @{}

function Note($name, $text) { Set-Content -Path (Join-Path $out $name) -Value $text -Encoding UTF8 }
function Step($text) { Add-Content -Path (Join-Path $out 'steps.txt') -Value ((Get-Date -Format 'HH:mm:ss') + ' ' + $text) -Encoding UTF8 }
Step 'the watcher started'

function Snap($tag) {
    $s = @{}
    $s.processes = @(Get-CimInstance Win32_Process | ForEach-Object { "$($_.Name)|$($_.ExecutablePath)" } | Sort-Object -Unique)
    $s.services = @(Get-CimInstance Win32_Service | ForEach-Object { "$($_.Name)|$($_.StartMode)|$($_.PathName)" } | Sort-Object)
    $s.drivers = @(Get-CimInstance Win32_SystemDriver | ForEach-Object { "$($_.Name)|$($_.StartMode)|$($_.PathName)" } | Sort-Object)
    $s.tasks = @(Get-ScheduledTask | ForEach-Object { "$($_.TaskPath)$($_.TaskName)|" + (($_.Actions | ForEach-Object { "$($_.Execute) $($_.Arguments)" }) -join ' ; ') } | Sort-Object)
    $run = @()
    foreach ($k in 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Run', 'HKLM:\Software\Microsoft\Windows\CurrentVersion\RunOnce',
                   'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce',
                   'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run') {
        if (Test-Path $k) {
            $p = Get-ItemProperty $k
            foreach ($n in $p.PSObject.Properties) { if ($n.Name -notlike 'PS*') { $run += "$k|$($n.Name)|$($n.Value)" } }
        }
    }
    $s.startup = @($run | Sort-Object)
    $s.hosts = (Get-FileHash "$env:WINDIR\System32\drivers\etc\hosts" -Algorithm SHA256).Hash
    $s.defender_off = @()
    try { $s.firewall = @(Get-NetFirewallRule -ErrorAction Stop | ForEach-Object { "$($_.Name)|$($_.Enabled)|$($_.Direction)|$($_.Action)" } | Sort-Object) } catch { $s.firewall = @() }
    $s | ConvertTo-Json -Depth 4 | Set-Content -Path (Join-Path $out "$tag.json") -Encoding UTF8
    # every file name on the disk: cmd's own dir is many times faster than PowerShell here, and it writes to the
    # Sandbox's own disk first: line by line into the shared notes folder took minutes (2026-12-26)
    $list = Join-Path $env:TEMP "$tag-files.txt"
    cmd /c "dir /s /b /a C:\ > `"$list`" 2>nul"
    Copy-Item $list (Join-Path $out "$tag-files.txt") -Force
    Remove-Item $list -Force
}

try {
    # --- the three recorders: programs started, names looked up, addresses tried ---
    auditpol /set /subcategory:"Process Creation" /success:enable | Out-Null
    $watchers.processes = ($LASTEXITCODE -eq 0)
    reg add 'HKLM\Software\Microsoft\Windows\CurrentVersion\Policies\System\Audit' /v ProcessCreationIncludeCmdLine_Enabled /t REG_DWORD /d 1 /f | Out-Null
    auditpol /set /subcategory:"Filtering Platform Connection" /success:enable /failure:enable | Out-Null
    $watchers.addresses = ($LASTEXITCODE -eq 0)
    wevtutil sl Microsoft-Windows-DNS-Client/Operational /e:true
    $watchers.names = ($LASTEXITCODE -eq 0)

    Step 'recorders on'
    # F-714: this throwaway Windows blocks a program without a signature it knows (Smart App Control, code 4551), and then the
    # trial shows nothing. Switched off IN HERE only, the way Microsoft's page "App Control for Business" says.
    $policy = 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy'
    $control = 'was off'
    try {
        if ([int](Get-ItemProperty $policy -ErrorAction Stop).VerifiedAndReputablePolicyState -ne 0) {
            Set-ItemProperty $policy -Name VerifiedAndReputablePolicyState -Value 0 -Type DWord -ErrorAction Stop
            '' | & "$env:WINDIR\System32\CiTool.exe" -r -json | Out-Null
            $control = $(if ($LASTEXITCODE -eq 0) { 'switched off' } else { 'still on' })
        }
    } catch { $control = 'not there' }
    Step "app control: $control"
    Start-Sleep -Seconds ([int]$job.settle)       # let the fresh Windows finish its own start-up noise
    Snap 'before'
    Step 'first look done'
    $start = Get-Date
    $ran = @{ command = $job.run; started = $false; ended = $false; code = $null; error = '' }
    if ($job.run) {
        $how = @('/d') + $(if ($job.late) { '/v:on' }) + @('/c', $job.run)
        try {
            $p = Start-Process -FilePath 'cmd.exe' -ArgumentList $how -WorkingDirectory 'C:\box\in' -PassThru -WindowStyle Hidden
            $ran.started = $true
            if ($p.WaitForExit([int]$job.seconds * 1000)) { $ran.ended = $true; $ran.code = $p.ExitCode }
            else { Start-Sleep -Seconds 1 }
        } catch { $ran.error = "$_" }
    } else {
        Start-Sleep -Seconds ([int]$job.seconds)
    }
    Start-Sleep -Seconds ([int]$job.after)        # what it started may still be busy
    Step 'the thing had its time'
    Snap 'after'
    Step 'second look done'

    $ev = @{ started = @(); names = @(); addresses = @() }
    try {
        $ev.started = @(Get-WinEvent -FilterHashtable @{ LogName = 'Security'; Id = 4688; StartTime = $start } -ErrorAction Stop | ForEach-Object {
            $x = [xml]$_.ToXml(); $d = @{}; foreach ($n in $x.Event.EventData.Data) { $d[$n.Name] = $n.'#text' }
            "$($d.NewProcessName)|$($d.CommandLine)|$($d.ParentProcessName)" })
    } catch { }
    try {
        $ev.names = @(Get-WinEvent -FilterHashtable @{ LogName = 'Microsoft-Windows-DNS-Client/Operational'; Id = 3006, 3008; StartTime = $start } -ErrorAction Stop | ForEach-Object {
            $x = [xml]$_.ToXml(); ($x.Event.EventData.Data | Where-Object Name -eq 'QueryName').'#text' } | Sort-Object -Unique)
    } catch { }
    try {
        $ev.addresses = @(Get-WinEvent -FilterHashtable @{ LogName = 'Security'; Id = 5156, 5157; StartTime = $start } -ErrorAction Stop | ForEach-Object {
            $x = [xml]$_.ToXml(); $d = @{}; foreach ($n in $x.Event.EventData.Data) { $d[$n.Name] = $n.'#text' }
            if ($d.Direction -eq '%%14593') { "$($d.DestAddress):$($d.DestPort)|$($d.Application)" } } | Sort-Object -Unique)
    } catch { }
    @{ ran = $ran; app_control = $control; watchers = $watchers; events = $ev; windows = [Environment]::OSVersion.Version.ToString() } |
        ConvertTo-Json -Depth 5 | Set-Content -Path (Join-Path $out 'run.json') -Encoding UTF8
} catch {
    Note 'error.txt' "$_"
}
Note 'done.txt' (Get-Date -Format o)
# safe_box.py closes the Sandbox from the outside (wsb stop) once this script has ended
