@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

echo ==========================================
echo   五子棋机器人 一键安装
echo ==========================================
echo.

where python >nul 2>nul
if errorlevel 1 goto :missing_python

where node >nul 2>nul
if errorlevel 1 goto :missing_node

echo [1/4] 正在安装 Python 依赖...
python -m pip install -r requirements.txt
if errorlevel 1 goto :fail

echo.
echo [2/4] 正在安装 Rapfi 引擎...
python scripts\setup_engine.py
if errorlevel 1 goto :fail

if not exist "gui_config.json" (
    echo.
    echo [3/4] 首次运行：正在创建 gui_config.json...
    copy /y "gui_config.example.json" "gui_config.json" >nul
    if errorlevel 1 goto :fail
) else (
    echo.
    echo [3/4] 已检测到 gui_config.json，保留现有配置。
)

echo.
echo [4/4] 正在创建桌面快捷方式...
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\create_shortcut.ps1"
if errorlevel 1 goto :fail

echo.
echo 安装完成，双击桌面 五子棋机器人 启动
echo.
pause
exit /b 0

:missing_python
echo.
echo [错误] 未检测到 Python。请先安装 Python 3.10 或更高版本，并勾选“Add python.exe to PATH”。
echo.
pause
exit /b 1

:missing_node
echo.
echo [错误] 未检测到 Node.js。请先安装 Node.js 22 或更高版本，并确保 node 已加入 PATH。
echo.
pause
exit /b 1

:fail
echo.
echo [错误] 安装未完成，请查看上方报错信息后重试。
echo.
pause
exit /b 1
