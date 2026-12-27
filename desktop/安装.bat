@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 python，请先安装 Python 3.10+ 并勾选 Add python.exe to PATH。
  pause
  exit /b 1
)
python "%~dp0install.py" %*
if errorlevel 1 echo.
if errorlevel 1 echo 安装过程中出现问题，请查看上方输出。
pause
