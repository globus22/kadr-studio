@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PY=py -3.13"
py -3.13 -V >nul 2>&1 || set "PY=python"
%PY% -E -s setup_local.py
if errorlevel 1 goto fail
%PY% -X utf8 -E -s setup_expressive_voice.py %*
if errorlevel 1 goto fail
popd
exit /b 0
:fail
echo Neural voice setup failed. Check the details above and try again.
pause
popd
exit /b 1
