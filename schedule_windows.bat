@echo off
schtasks /create /tn "JobRadar" /tr "\"%~dp0daily.bat\"" /sc daily /st 07:00 /f
echo Done. Your job list will refresh every day at 7:00 AM while this computer is on.
pause
