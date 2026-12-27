@echo off
setlocal
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
set "HERE=%~dp0"
set "GUI=0"

if "%~1"=="" set "GUI=1"
if "%GUI%"=="1" goto :gui

echo OMSI 12TM Decryptor (O3D branch) - drag-and-drop mode
where py >nul 2>nul
if not errorlevel 1 (
    py -3 "%HERE%o3d_decrypt.py" %* --out-dir "%HERE%decrypted" --overwrite
) else (
    python "%HERE%o3d_decrypt.py" %* --out-dir "%HERE%decrypted" --overwrite
)
if errorlevel 1 (
    echo.
    echo Finished with errors. See the messages above.
) else (
    echo.
    echo Done. Output folder: "%HERE%decrypted"
)
echo.
pause
exit /b %errorlevel%

:gui
if not exist "%HERE%o3d_gui.pyw" (
    echo o3d_gui.pyw was not found next to this launcher.
    pause
    exit /b 1
)
where pyw >nul 2>nul
if not errorlevel 1 (
    start "" pyw -3 "%HERE%o3d_gui.pyw"
) else (
    start "" pythonw "%HERE%o3d_gui.pyw"
)
exit /b 0
