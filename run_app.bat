@echo off
cd /d "%~dp0"
python -m flet app_main.py --host localhost --port 8080
pause
