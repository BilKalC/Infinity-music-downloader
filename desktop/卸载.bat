@echo off
chcp 65001 >nul
set "HERE=%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 python。
  pause
  exit /b 1
)
pushd "%TEMP%"
python "%HERE%uninstall.py" %*
popd
pause
