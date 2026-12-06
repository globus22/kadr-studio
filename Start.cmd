@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PY=py -3.13"
py -3.13 -V >nul 2>&1 || set "PY=python"
%PY% -E -s setup_local.py || goto fail
%PY% -E -s studio.py || goto fail
popd
exit /b 0
:fail
echo Check Python 3.13 x64 and INSTALL.txt.
pause
popd
exit /b 1
