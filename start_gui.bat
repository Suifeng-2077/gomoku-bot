@echo off
cd /d "%~dp0"
python -m gomoku_bot.gui
if errorlevel 1 pause
