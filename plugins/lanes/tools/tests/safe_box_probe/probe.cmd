@echo off
rem A harmless stand-in of our own for safe_box.py's proof: it does five known things, and the report must name each one.
rem It is only ever run inside Windows Sandbox (safe_box.py try <this folder> --run probe.cmd).
echo lanes box probe > "%ProgramData%\lanes-box-probe.txt"
copy /y "%~f0" "%ProgramData%\lanes-box-probe-copy.cmd" > nul
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v LanesBoxProbe /t REG_SZ /d "%ProgramData%\lanes-box-probe-copy.cmd" /f > nul
rem /ru SYSTEM: inside the Sandbox this runs as Windows itself, which cannot make a task "for the user who logs on"
schtasks /create /tn LanesBoxProbe /tr "%ProgramData%\lanes-box-probe-copy.cmd" /sc onlogon /ru SYSTEM /f > nul 2>&1
nslookup lanes-box-probe.example > nul 2>&1
powershell -NoProfile -Command "try { (New-Object Net.Sockets.TcpClient).Connect('203.0.113.7', 443) } catch { }; try { [Net.Dns]::GetHostAddresses('lanes-box-probe-two.example') } catch { }"
rem something left running (not notepad: with no desktop its start waits for a click nobody can give, seen 2026-12-26)
start "" /b ping -n 600 127.0.0.1 > nul
