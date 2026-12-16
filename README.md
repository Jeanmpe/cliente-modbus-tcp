# Cliente Modbus TCP escrito a mano

Práctica 1 · **Redes de Comunicación Industriales** (MUAECI)
Autor: **Jean Michael Pelayo García**

Cliente Modbus TCP completo escrito desde cero en Python, byte a byte, **solo con la biblioteca estándar**
(`socket`, `struct`, `time`, `sys`; ninguna biblioteca Modbus). Implementa el nivel básico y el avanzado
del guion, y se ha probado contra el simulador del laboratorio.

```
 modbus_cli.py ──usa──▶ modbus_tcp.py ──TCP 127.0.0.1:5020──▶ Simulador Modbus (servidor)
 (línea de órdenes)     (biblioteca)     MBAP (7 B) + PDU       memoria + analizador de tramas
```

📄 **Informe de entrega:** [`informe/Informe_Practica1_ModbusTCP.pdf`](informe/Informe_Practica1_ModbusTCP.pdf)
📦 **Carpeta `practica1` lista para el corrector:** `practica1.zip` en [Releases](../../releases/latest) (solo `modbus_tcp.py` y `modbus_cli.py`)  
💾 **Menú interactivo para Windows (extra, opcional):** `ModbusMenu.exe` en la misma release

## Qué se entrega

Lo que pide el guion es la carpeta **`practica1`** con dos ficheros:

| Fichero | Contenido |
|---|---|
| [`practica1/modbus_tcp.py`](practica1/modbus_tcp.py) | La biblioteca: cabecera MBAP, una clase por función (01, 02, 03, 04, 05, 06, 0F, 10 y 17), cliente TCP, excepciones (`ExcepcionModbus`, `ErrorTimeout`, `ErrorConexion`, `ErrorProtocolo`, `ErrorArgumento`) y funciones atajo. Incluye la variable `AUTOR`. |
| [`practica1/modbus_cli.py`](practica1/modbus_cli.py) | El programa de línea de órdenes del nivel avanzado, con la salida y los códigos de salida exactos del guion. |

El resto del repositorio es material de apoyo:

| Carpeta / fichero | Contenido |
|---|---|
| [`pruebas/autoprueba.py`](pruebas/autoprueba.py) | Compara las tramas que genera la biblioteca con las del guion, sin simulador. |
| [`pruebas/secuencia_guion.py`](pruebas/secuencia_guion.py) | Repite contra el simulador los 10 ejemplos del guion en una sola conexión y comprueba que TX y RX coinciden byte a byte. |
| [`practica1/modbus_menu.py`](practica1/modbus_menu.py) | Extra no pedido: menú interactivo que usa la biblioteca. `construir_ejecutable.bat` / `.sh` lo empaquetan con PyInstaller. |
| [`informe/`](informe) | Informe en PDF, su fuente HTML y las evidencias de las pruebas (`informe/evidencias/`). |

## Uso

Solo necesita Python 3 (probado con 3.14 en Ubuntu/WSL y con 3.13 en Windows). Se trabaja en un solo PC: el simulador escucha en `127.0.0.1:5020`
(en Linux, un usuario normal no puede abrir el 502).

```bash
# Simulador del laboratorio (no incluido en el repositorio)
chmod +x SimuladorModbus && ./SimuladorModbus

# Línea de órdenes
cd practica1
python3 modbus_cli.py --puerto 5020 leer-holding 107 3
python3 modbus_cli.py --puerto 5020 --traza escribir-registro 1 -5
python3 modbus_cli.py --puerto 5020 leer-escribir 3 6 14 0xFF 0xFF 0xFF
```

Órdenes: `leer-coils`, `leer-entradas`, `leer-holding`, `leer-input` (dirección y cantidad),
`escribir-coil`, `escribir-registro` (dirección y valor), `escribir-coils`, `escribir-registros`
(dirección y valores) y `leer-escribir` (dirección de lectura, cantidad, dirección de escritura y valores).
Opciones: `--ip`, `--puerto`, `--unidad`, `--timeout`, `--traza` (la traza TX/RX va a la salida de error,
para que la salida estándar mantenga el formato exacto).

| Caso | Salida | Código |
|---|---|---|
| Lectura de bits | `direccion valor` (una línea por bit) | 0 |
| Lectura de registros | `direccion sin_signo con_signo 0xHHHH` | 0 |
| Escritura correcta | `OK` | 0 |
| Argumento fuera de rango | `ARGUMENTO INVALIDO: <motivo>` | 2 |
| Excepción Modbus | `EXCEPCION 0xCC NOMBRE` | 3 |
| Timeout | `TIMEOUT` | 4 |
| Error de conexión | `ERROR DE CONEXION: <motivo>` | 5 |
| Error de protocolo | `ERROR DE PROTOCOLO: <motivo>` | 6 |

Desde la consola de Python:

```python
>>> from modbus_tcp import *
>>> c = ClienteModbusTCP("127.0.0.1", 5020, traza=True)
>>> c.conectar()
>>> c.leer_holding_registers(107, 3)
TX: 00 01 00 00 00 06 01 03 00 6B 00 03
RX: 00 01 00 00 00 09 01 03 06 02 2B 00 00 00 64
[555, 0, 100]
```

## Pruebas

```bash
python3 pruebas/autoprueba.py                       # sin simulador
python3 pruebas/secuencia_guion.py 127.0.0.1 5020   # con el simulador y la memoria del guion cargada
```

Resultado: las 10 tramas de ejemplo del guion salen idénticas byte a byte, y cada código de salida de
`modbus_cli.py` se ha provocado contra el simulador. Las salidas completas están en
[`informe/evidencias/`](informe/evidencias).

## Lo que no está en el repositorio

El guion de la práctica y el simulador son material de la asignatura y no se redistribuyen.
Los ejecutables no van en git: se publican en *Releases*.
