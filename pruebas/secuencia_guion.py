#!/usr/bin/env python3
"""Repite contra el simulador los ejemplos del guion y compara cada trama.

Usa la biblioteca propia (practica1/modbus_tcp.py) en una sola conexión, con
la traza activada. Como el cliente numera las transacciones 1, 2, 3..., los
Transaction ID coinciden con los del guion. La transacción 9, que el guion no
usa, se aprovecha para comprobar lo que escribió la función 10.

Antes de ejecutarlo, en la pestaña «Servidor y memoria» del simulador se
cargan los valores que suponen los ejemplos del guion:

    coils 20..29          = 1,0,1,1,0,0,1,0,1,1
    entradas discretas 0..4 = 1,1,0,0,1
    holding 107..109      = 555, 0, 100
    holding 3..8          = 0x00FE, 0x0ACD, 1, 3, 0x000D, 0x00FF
    input register 8      = 10

Uso:  python3 pruebas/secuencia_guion.py [IP] [PUERTO]     (por defecto 127.0.0.1 5020)
"""
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "practica1"))
from modbus_tcp import AUTOR, ClienteModbusTCP, ExcepcionModbus  # noqa: E402

ip = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
puerto = int(sys.argv[2]) if len(sys.argv) > 2 else 5020

# (descripción, llamada, TX del guion, RX del guion). None = no está en el guion.
PASOS = [
    ("FC01 leer 10 coils desde la 20", lambda c: c.leer_coils(20, 10),
     "00 01 00 00 00 06 01 01 00 14 00 0A", "00 01 00 00 00 05 01 01 02 4D 03"),
    ("FC02 leer 5 entradas desde la 0", lambda c: c.leer_entradas_discretas(0, 5),
     "00 02 00 00 00 06 01 02 00 00 00 05", "00 02 00 00 00 04 01 02 01 13"),
    ("FC03 leer 3 holding desde el 107", lambda c: c.leer_holding_registers(107, 3),
     "00 03 00 00 00 06 01 03 00 6B 00 03", "00 03 00 00 00 09 01 03 06 02 2B 00 00 00 64"),
    ("FC04 leer 1 input register desde el 8", lambda c: c.leer_input_registers(8, 1),
     "00 04 00 00 00 06 01 04 00 08 00 01", "00 04 00 00 00 05 01 04 02 00 0A"),
    ("FC05 coil 172 a ON", lambda c: c.escribir_coil(172, True),
     "00 05 00 00 00 06 01 05 00 AC FF 00", "00 05 00 00 00 06 01 05 00 AC FF 00"),
    ("FC06 registro 1 = 3", lambda c: c.escribir_registro(1, 3),
     "00 06 00 00 00 06 01 06 00 01 00 03", "00 06 00 00 00 06 01 06 00 01 00 03"),
    ("FC0F 10 coils desde la 19", lambda c: c.escribir_coils(19, [1, 0, 1, 1, 0, 0, 1, 1, 1, 0]),
     "00 07 00 00 00 09 01 0F 00 13 00 0A 02 CD 01", "00 07 00 00 00 06 01 0F 00 13 00 0A"),
    ("FC10 registros 1 y 2 = 0x000A, 0x0102", lambda c: c.escribir_registros(1, [0x000A, 0x0102]),
     "00 08 00 00 00 0B 01 10 00 01 00 02 04 00 0A 01 02", "00 08 00 00 00 06 01 10 00 01 00 02"),
    ("(comprobación) FC03 leer los registros 1 y 2", lambda c: c.leer_holding_registers(1, 2),
     None, None),
    ("FC17 escribir 14..16 = 0xFF y leer 3..8", lambda c: c.leer_escribir_registros(3, 6, 14, [0xFF] * 3),
     "00 0A 00 00 00 11 01 17 00 03 00 06 00 0E 00 03 06 00 FF 00 FF 00 FF",
     "00 0A 00 00 00 0F 01 17 0C 00 FE 0A CD 00 01 00 03 00 0D 00 FF"),
    ("Excepción: leer el registro 10000", lambda c: c.leer_holding_registers(10000, 1),
     "00 0B 00 00 00 06 01 03 27 10 00 01", "00 0B 00 00 00 03 01 83 02"),
]

traza = io.StringIO()
fallos = 0
print("Biblioteca de", AUTOR, "· simulador en {}:{}".format(ip, puerto))
with ClienteModbusTCP(ip, puerto, traza=True, salida_traza=traza) as cliente:
    for descripcion, llamada, tx_guion, rx_guion in PASOS:
        inicio = traza.tell()
        try:
            resultado = llamada(cliente)
        except ExcepcionModbus as error:
            resultado = "ExcepcionModbus: {}".format(error)
        traza.seek(inicio)
        lineas = traza.read().splitlines()
        tx = next(l[4:] for l in lineas if l.startswith("TX: "))
        rx = [l[4:] for l in lineas if l.startswith("RX: ")][-1]
        print("\n" + descripcion)
        print("  TX: " + tx)
        print("  RX: " + rx)
        print("  resultado:", resultado)
        if tx_guion is not None:
            igual = tx == tx_guion and rx == rx_guion
            fallos += not igual
            print("  " + ("OK: TX y RX idénticas a las del guion" if igual
                          else "DISTINTA del guion:\n    TX guion: {}\n    RX guion: {}".format(tx_guion, rx_guion)))
    print("\nCliente tras la excepción:", cliente)

print("\n{} de 10 ejemplos del guion idénticos byte a byte".format(10 - fallos))
sys.exit(1 if fallos else 0)
