@echo off
cd /d "%~dp0"
where py >nul 2>nul && (py -3 lily_cut.py %*) || (python lily_cut.py %*)
pause
