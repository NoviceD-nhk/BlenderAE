@echo off
setlocal
pushd "%~dp0"
pwsh.exe -NoLogo -NoProfile -File "%~dp0tools\Start-BlenderAE.ps1" -Example Beacon
if errorlevel 1 pause
popd
endlocal
