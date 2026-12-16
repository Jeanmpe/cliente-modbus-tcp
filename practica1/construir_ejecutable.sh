#!/bin/sh
# Genera ejecutables/ModbusMenu (Linux) a partir de modbus_menu.py.
# Requisitos: python3 y el paquete venv (en Ubuntu: sudo apt install python3-venv).
# PyInstaller se instala en un entorno virtual aparte (/tmp), sin tocar el
# Python del sistema.
set -e
cd "$(dirname "$0")"
VENV=/tmp/modbus_menu_build

[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install --quiet pyinstaller
"$VENV/bin/python" -m PyInstaller --noconfirm --onefile --console \
    --name ModbusMenu --distpath ejecutables \
    --workpath "$VENV/build" --specpath "$VENV/build" \
    modbus_menu.py

echo "Listo: $(pwd)/ejecutables/ModbusMenu"
