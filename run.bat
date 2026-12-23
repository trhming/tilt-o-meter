@echo off
setlocal
set "PYTHONUTF8=1"
where py >nul 2>&1
if errorlevel 1 goto python
py -3 "%~dp0run.py" %*
goto done
:python
python "%~dp0run.py" %*
:done
set "rc=%errorlevel%"
if not "%rc%"=="0" if "%~1"=="" pause
exit /b %rc%
