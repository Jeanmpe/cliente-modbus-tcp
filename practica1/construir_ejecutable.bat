@echo off
rem Genera ejecutables\ModbusMenu.exe (Windows) a partir de modbus_menu.py.
rem Requisito: Python 3 instalado. PyInstaller se instala en un entorno
rem virtual aparte (en %TEMP%), sin tocar el Python del sistema.
setlocal
cd /d "%~dp0"
set "VENV=%TEMP%\modbus_menu_build"

if not exist "%VENV%\Scripts\python.exe" (
    python -m venv "%VENV%" || goto :error
)
"%VENV%\Scripts\python.exe" -m pip install --quiet pyinstaller || goto :error
"%VENV%\Scripts\python.exe" -m PyInstaller --noconfirm --onefile --console ^
    --name ModbusMenu --distpath ejecutables ^
    --workpath "%VENV%\build" --specpath "%VENV%\build" ^
    modbus_menu.py || goto :error

echo.
echo Listo: %~dp0ejecutables\ModbusMenu.exe
pause
exit /b 0

:error
echo.
echo No se pudo generar el ejecutable.
pause
exit /b 1
