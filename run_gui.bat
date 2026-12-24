@echo off
setlocal
cd /d "%~dp0"
where pyw >nul 2>nul
if not errorlevel 1 (
    start "" pyw -3 "%~dp0o3d_gui.pyw" %*
) else (
    start "" pythonw "%~dp0o3d_gui.pyw" %*
)
exit /b 0
