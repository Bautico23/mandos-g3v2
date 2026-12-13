@echo off
rem Diagnostico de conexion: solo lee la version y el menu del mando. No cambia nada.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (set "PY=py -3") else (set "PY=python")
%PY% -c "import bleak" 2>nul || %PY% -m pip install --user "bleak>=0.22"
echo Cerra Keylinker y prende el mando. Tarda menos de un minuto...
%PY% -m g3v2.diagnostico diagnostico.txt
start "" notepad diagnostico.txt
pause
