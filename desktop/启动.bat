@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
set "RUN="
where pythonw >nul 2>nul
if not errorlevel 1 set "RUN=pythonw"
if not defined RUN (
  if exist "%~dp0pythonw_path.txt" set /p RUN=<"%~dp0pythonw_path.txt"
)
if not defined RUN (
  where pyw >nul 2>nul
  if not errorlevel 1 set "RUN=pyw -3"
)
if not defined RUN (
  echo [错误] 未找到 Python，请先安装 Python 3.10 或更高版本，并勾选 Add python.exe to PATH。
  pause
  exit /b 1
)
start "" %RUN% "%~dp0server.py" --desktop
exit /b 0
