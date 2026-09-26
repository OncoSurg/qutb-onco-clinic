@echo off
rem Start Qutb Onco Clinic locally and open it in the default browser.
rem Keep this window open while using the system; close it to stop the server.
chcp 65001 >nul
cd /d "%~dp0oncoclinic"
echo Qutb Onco Clinic: http://127.0.0.1:8000
echo Close this window to stop the server.
start "" cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8000"
"%~dp0venv\Scripts\python.exe" manage.py runserver 127.0.0.1:8000
pause
