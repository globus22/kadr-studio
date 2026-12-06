@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PY=py -3.13"
py -3.13 -V >nul 2>&1 || set "PY=python"
%PY% -E -s control.py
if errorlevel 1 (
 pause
 exit /b 1
)
call Start.cmd
popd

