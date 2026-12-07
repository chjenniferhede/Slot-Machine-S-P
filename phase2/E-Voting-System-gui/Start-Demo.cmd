@echo off
rem Double-click to start the E-Voting demo with its demo accounts ready.
rem The first start creates the accounts. Their passwords are printed in this
rem window and saved in evote-data\demo-accounts.txt (keep that file private).
rem Stop the demo with Ctrl-C in this window.
setlocal
cd /d "%~dp0"
title Zero Trust E-Voting demo
where py >nul 2>&1 && (set "PYTHON=py -3") || (set "PYTHON=python")
%PYTHON% -m demo %*
if errorlevel 1 pause
