@echo off
setlocal
pushd "%~dp0" || exit /b 1
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop';$shell=New-Object -ComObject WScript.Shell;$link=Join-Path ([Environment]::GetFolderPath('Startup')) 'Kadr-Studio-Local.lnk';if(Test-Path -LiteralPath $link){$a=$shell.CreateShortcut($link);if($a.WorkingDirectory -ne $PWD.Path){throw 'Shortcut belongs to another installation'};if((Read-Host 'Remove Kadr from startup? [Y/N]') -eq 'Y'){Remove-Item -LiteralPath $link}}elseif((Read-Host 'Start Kadr in the background at Windows sign-in? [Y/N]') -eq 'Y'){$py=(Get-Command python.exe).Source;$a=$shell.CreateShortcut($link);$a.TargetPath=Join-Path (Split-Path $py) 'pythonw.exe';if(!(Test-Path -LiteralPath $a.TargetPath)){throw 'pythonw.exe missing'};$a.WorkingDirectory=$PWD.Path;$a.Arguments='-E -s studio.py --no-browser';$a.Description='Kadr local server';$a.Save()}"
if errorlevel 1 pause
popd
