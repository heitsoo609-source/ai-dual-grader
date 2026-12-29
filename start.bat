@echo off
chcp 65001 >nul
rem Windows：双击启动（需已安装 Python 3.9+ 并勾选 Add to PATH）
cd /d %~dp0
where python >nul 2>nul || (echo 未找到 python，请先安装 Python 3.9+ 并勾选 Add to PATH & pause & exit /b 1)
python app.py
pause
