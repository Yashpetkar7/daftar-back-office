@echo off
rem Start Daftar on Windows: API on http://localhost:8000, web app on http://localhost:3000.
rem Other commands: start.cmd test | start.cmd eval | start.cmd data | start.cmd check
where py >nul 2>nul && (py -3 "%~dp0scripts\start.py" %*) || (python "%~dp0scripts\start.py" %*)
