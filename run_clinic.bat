@echo off
rem Qutb Onco Clinic server: this computer and every device on the clinic network.
rem Keep this window open during clinic hours. Closing it stops the system for everyone.
chcp 65001 >nul
cd /d "%~dp0oncoclinic"
set PY="%~dp0venv\Scripts\python.exe"

rem Already running (e.g. the file was double-clicked twice): just open the browser, never start a second copy
netstat -ano | findstr /r /c:":8000 .*LISTENING" >nul
if not errorlevel 1 (
    echo Qutb Onco Clinic is already running. Opening the browser...
    start http://127.0.0.1:8000
    timeout /t 4 >nul
    goto :eof
)

%PY% manage.py prepare_server || goto :error
%PY% manage.py backup_clinic --daily
%PY% manage.py migrate --noinput -v 0 || goto :error
%PY% manage.py collectstatic --noinput -v 0 || goto :error

echo.
echo Qutb Onco Clinic is running. Close this window to stop it.
start "" cmd /c "timeout /t 4 >nul & start http://127.0.0.1:8000"
"%~dp0venv\Scripts\waitress-serve.exe" --listen=0.0.0.0:8000 --threads=8 oncoclinic_core.wsgi:application
goto :eof

:error
echo.
echo Something went wrong. Take a photo of this window and send it to support.
pause
