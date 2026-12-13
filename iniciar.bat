@echo off
rem Abre el configurador de los mandos Machenike G3 V2.
rem La primera vez instala la libreria bleak (Bluetooth) para tu usuario.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  set "PY=py -3"
  set "PYW=pyw -3"
) else (
  set "PY=python"
  set "PYW=pythonw"
)
%PY% -c "import bleak" 2>nul || %PY% -m pip install --user "bleak>=0.22"
if errorlevel 1 (
  echo No pude instalar bleak. Revisa que Python este instalado y con internet.
  pause
  exit /b 1
)
start "" %PYW% -m g3v2.gui
