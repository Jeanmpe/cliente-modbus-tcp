"""Compara las tramas de la biblioteca con las del guion, sin necesidad de simulador.

Uso:  python3 pruebas/autoprueba.py
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "practica1"))
from modbus_tcp import *

# (Transaction ID, petición, trama TX del guion)
PETICIONES = [
    (0x01, LeerCoils(20, 10),             "00 01 00 00 00 06 01 01 00 14 00 0A"),
    (0x02, LeerEntradasDiscretas(0, 5),   "00 02 00 00 00 06 01 02 00 00 00 05"),
    (0x03, LeerHoldingRegisters(107, 3),  "00 03 00 00 00 06 01 03 00 6B 00 03"),
    (0x04, LeerInputRegisters(8, 1),      "00 04 00 00 00 06 01 04 00 08 00 01"),
    (0x05, EscribirCoil(172, True),       "00 05 00 00 00 06 01 05 00 AC FF 00"),
    (0x06, EscribirRegistro(1, 3),        "00 06 00 00 00 06 01 06 00 01 00 03"),
    (0x07, EscribirCoils(19, [1, 0, 1, 1, 0, 0, 1, 1, 1, 0]),
           "00 07 00 00 00 09 01 0F 00 13 00 0A 02 CD 01"),
    (0x08, EscribirRegistros(1, [0x000A, 0x0102]),
           "00 08 00 00 00 0B 01 10 00 01 00 02 04 00 0A 01 02"),
    (0x0A, LeerEscribirRegistros(3, 6, 14, [0xFF, 0xFF, 0xFF]),
           "00 0A 00 00 00 11 01 17 00 03 00 06 00 0E 00 03 06 00 FF 00 FF 00 FF"),
    (0x0B, LeerHoldingRegisters(10000, 1), "00 0B 00 00 00 06 01 03 27 10 00 01"),
]
for transaccion, peticion, esperada in PETICIONES:
    pdu = peticion.pdu()
    trama = formatear_hex(CabeceraMBAP.para_pdu(transaccion, pdu).empaquetar() + pdu)
    print("OK " if trama == esperada else "MAL", peticion.NOMBRE)
    if trama != esperada:
        print("    tuya:  ", trama, "\n    guion: ", esperada)

# (petición, PDU de la respuesta del guion, resultado esperado)
RESPUESTAS = [
    (LeerCoils(20, 10), "01 02 4D 03",
     [True, False, True, True, False, False, True, False, True, True]),
    (LeerHoldingRegisters(107, 3), "03 06 02 2B 00 00 00 64", [555, 0, 100]),
    (EscribirRegistros(1, [10, 0x0102]), "10 00 01 00 02", (1, 2)),
]
for peticion, pdu, esperado in RESPUESTAS:
    resultado = peticion.parsear_respuesta(bytes.fromhex(pdu)[1:])
    print("OK " if resultado == esperado else "MAL", peticion.NOMBRE, "->", resultado)
