@echo off
rem Double-click for a clean demo: the current data moves to
rem evote-data\backup-<date-time> (nothing is deleted), new demo accounts with
rem new passwords are created, and the demo starts.
choice /c YN /m "Move the current demo data to a backup folder and start with new demo accounts"
rem Anything but an explicit Y (N, Ctrl-C, an error) changes nothing.
if errorlevel 2 exit /b 0
if not errorlevel 1 exit /b 0
call "%~dp0Start-Demo.cmd" --fresh %*
