#!/usr/bin/env python3
"""
modbus_cli.py - Programa de línea de órdenes para el cliente Modbus TCP.

Ejecuta una sola petición Modbus con la biblioteca propia ``modbus_tcp``::

    python3 modbus_cli.py [--ip IP] [--puerto P] [--unidad U] [--timeout S]
                          [--traza] ORDEN ARGUMENTOS

Órdenes:

    leer-coils         DIRECCION CANTIDAD
    leer-entradas      DIRECCION CANTIDAD
    leer-holding       DIRECCION CANTIDAD
    leer-input         DIRECCION CANTIDAD
    escribir-coil      DIRECCION VALOR
    escribir-registro  DIRECCION VALOR
    escribir-coils     DIRECCION VALOR [VALOR ...]
    escribir-registros DIRECCION VALOR [VALOR ...]
    leer-escribir      DIR_LECTURA CANTIDAD DIR_ESCRITURA VALOR [VALOR ...]

Los números admiten decimal, hexadecimal (``0x...``) y negativos. Los
valores de coil admiten ``0``/``1``, ``on``/``off`` y ``true``/``false``.
Las listas de valores pueden separarse por espacios o por comas.

Salida (exacta) y código de salida:

    =========================  ============================================  ==
    Caso                       Salida                                        Cód
    =========================  ============================================  ==
    Lectura de bits            ``direccion valor`` (una línea por bit)        0
    Lectura de registros       ``direccion sin_signo con_signo 0xHHHH``       0
    Escritura correcta         ``OK``                                         0
    Argumento fuera de rango   ``ARGUMENTO INVALIDO: <motivo>``               2
    Excepción Modbus           ``EXCEPCION 0xCC NOMBRE``                      3
    Timeout                    ``TIMEOUT``                                    4
    Error de conexión          ``ERROR DE CONEXION: <motivo>``                5
    Error de protocolo         ``ERROR DE PROTOCOLO: <motivo>``               6
    =========================  ============================================  ==

Con ``--traza`` las tramas TX/RX se imprimen por la salida de error, de modo
que la salida estándar mantiene siempre el formato exacto.
"""

import argparse
import os
import sys

# Permite ejecutar el programa desde cualquier directorio: la biblioteca está
# en la misma carpeta que este archivo.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modbus_tcp import (  # noqa: E402  (import tras ajustar sys.path)
    ClienteModbusTCP,
    ErrorArgumento,
    ErrorConexion,
    ErrorProtocolo,
    ErrorTimeout,
    EscribirCoil,
    EscribirCoils,
    EscribirRegistro,
    EscribirRegistros,
    ExcepcionModbus,
    LecturaBits,
    LecturaRegistros,
    LeerCoils,
    LeerEntradasDiscretas,
    LeerEscribirRegistros,
    LeerHoldingRegisters,
    LeerInputRegisters,
    con_signo,
)

# Códigos de salida definidos por la especificación.
SALIDA_OK = 0
SALIDA_ARGUMENTO_INVALIDO = 2
SALIDA_EXCEPCION_MODBUS = 3
SALIDA_TIMEOUT = 4
SALIDA_ERROR_CONEXION = 5
SALIDA_ERROR_PROTOCOLO = 6


class ArgumentoInvalido(Exception):
    """Error en los argumentos de la línea de órdenes (código de salida 2)."""


# =============================================================================
# Conversión de argumentos
# =============================================================================

def entero(texto):
    """Convierte un argumento en entero: decimal, ``0x..``, ``0b..`` o negativo.

    Raises:
        ArgumentoInvalido: si el texto no representa un entero.
    """
    limpio = texto.strip()
    try:
        return int(limpio, 0)
    except ValueError:
        pass
    try:
        # int(..., 0) rechaza ceros a la izquierda ("010"); en decimal valen.
        return int(limpio, 10)
    except ValueError:
        raise ArgumentoInvalido(
            "'{}' no es un numero entero".format(texto)) from None


_VALORES_COIL = {
    "1": True, "on": True, "true": True, "si": True,
    "0": False, "off": False, "false": False, "no": False,
}


def valor_coil(texto):
    """Convierte un argumento de coil en ``bool``.

    Raises:
        ArgumentoInvalido: si el texto no representa ON ni OFF.
    """
    clave = texto.strip().lower()
    if clave in _VALORES_COIL:
        return _VALORES_COIL[clave]
    raise ArgumentoInvalido(
        "valor de coil '{}' invalido (usar 0/1, on/off)".format(texto))


def separar_lista(textos):
    """Aplana argumentos que pueden venir separados por espacios o comas."""
    elementos = []
    for texto in textos:
        elementos.extend(p for p in texto.split(",") if p.strip())
    if not elementos:
        raise ArgumentoInvalido("no se ha indicado ningun valor")
    return elementos


# =============================================================================
# Órdenes: cada una traduce sus argumentos en una petición de la biblioteca
# =============================================================================

def _construir_lectura(clase):
    def construir(args):
        return clase(entero(args.direccion), entero(args.cantidad))
    return construir


def _construir_escribir_coil(args):
    return EscribirCoil(entero(args.direccion), valor_coil(args.valor))


def _construir_escribir_registro(args):
    return EscribirRegistro(entero(args.direccion), entero(args.valor))


def _construir_escribir_coils(args):
    valores = [valor_coil(v) for v in separar_lista(args.valores)]
    return EscribirCoils(entero(args.direccion), valores)


def _construir_escribir_registros(args):
    valores = [entero(v) for v in separar_lista(args.valores)]
    return EscribirRegistros(entero(args.direccion), valores)


def _construir_leer_escribir(args):
    valores = [entero(v) for v in separar_lista(args.valores)]
    return LeerEscribirRegistros(
        entero(args.direccion_lectura), entero(args.cantidad),
        entero(args.direccion_escritura), valores)


#: orden -> (argumentos posicionales, función que construye la petición)
ORDENES = {
    "leer-coils": (("direccion", "cantidad"), _construir_lectura(LeerCoils)),
    "leer-entradas": (("direccion", "cantidad"),
                      _construir_lectura(LeerEntradasDiscretas)),
    "leer-holding": (("direccion", "cantidad"),
                     _construir_lectura(LeerHoldingRegisters)),
    "leer-input": (("direccion", "cantidad"),
                   _construir_lectura(LeerInputRegisters)),
    "escribir-coil": (("direccion", "valor"), _construir_escribir_coil),
    "escribir-registro": (("direccion", "valor"),
                          _construir_escribir_registro),
    "escribir-coils": (("direccion", "valores+"), _construir_escribir_coils),
    "escribir-registros": (("direccion", "valores+"),
                           _construir_escribir_registros),
    "leer-escribir": (("direccion_lectura", "cantidad", "direccion_escritura",
                       "valores+"), _construir_leer_escribir),
}


# =============================================================================
# Análisis de la línea de órdenes
# =============================================================================

class AnalizadorArgumentos(argparse.ArgumentParser):
    """``ArgumentParser`` que informa de los errores con el formato exigido.

    Por defecto ``argparse`` imprime el uso y sale con código 2; aquí se
    sustituye por ``ARGUMENTO INVALIDO: <motivo>`` (mismo código 2).
    """

    def error(self, message):
        raise ArgumentoInvalido(message)


def crear_analizador():
    """Construye el analizador con las opciones globales y una subórden por
    cada operación de :data:`ORDENES`."""
    analizador = AnalizadorArgumentos(
        prog="modbus_cli.py",
        description="Ejecuta una peticion Modbus TCP con la biblioteca "
                    "propia modbus_tcp.")
    analizador.add_argument("--ip", default="127.0.0.1",
                            help="IP del servidor (por defecto 127.0.0.1)")
    analizador.add_argument("--puerto", default="502",
                            help="puerto TCP (por defecto 502)")
    analizador.add_argument("--unidad", default="1",
                            help="Unit ID (por defecto 1)")
    analizador.add_argument("--timeout", default="3",
                            help="segundos de espera (por defecto 3)")
    analizador.add_argument("--traza", action="store_true",
                            help="muestra las tramas TX/RX en hexadecimal")

    subordenes = analizador.add_subparsers(dest="orden", metavar="ORDEN")
    for nombre, (posicionales, _) in ORDENES.items():
        sub = subordenes.add_parser(nombre)
        for posicional in posicionales:
            if posicional.endswith("+"):
                sub.add_argument(posicional[:-1], nargs="+")
            else:
                sub.add_argument(posicional)
    return analizador


def validar_opciones(args):
    """Convierte y comprueba las opciones globales.

    Returns:
        Tupla ``(puerto, unidad, timeout)``.

    Raises:
        ArgumentoInvalido: si alguna opción está fuera de rango.
    """
    puerto = entero(args.puerto)
    if not 1 <= puerto <= 65535:
        raise ArgumentoInvalido(
            "puerto fuera de rango: {} (permitido 1..65535)".format(puerto))
    unidad = entero(args.unidad)
    if not 0 <= unidad <= 255:
        raise ArgumentoInvalido(
            "unidad fuera de rango: {} (permitido 0..255)".format(unidad))
    try:
        timeout = float(args.timeout)
    except ValueError:
        raise ArgumentoInvalido(
            "timeout '{}' no es un numero".format(args.timeout)) from None
    if not timeout > 0:
        raise ArgumentoInvalido(
            "timeout debe ser mayor que 0 (recibido {})".format(args.timeout))
    return puerto, unidad, timeout


# =============================================================================
# Presentación de resultados
# =============================================================================

def imprimir_resultado(peticion, resultado):
    """Imprime el resultado con el formato exacto de la especificación."""
    if isinstance(peticion, LecturaBits):
        for desplazamiento, bit in enumerate(resultado):
            print("{} {}".format(peticion.direccion + desplazamiento,
                                 int(bit)))
    elif isinstance(peticion, LecturaRegistros):
        # Lecturas de registros (03, 04) y combinada (17).
        for desplazamiento, registro in enumerate(resultado):
            print("{} {} {} 0x{:04X}".format(
                peticion.direccion + desplazamiento, registro,
                con_signo(registro), registro))
    else:
        print("OK")


# =============================================================================
# Programa principal
# =============================================================================

def main(argv=None):
    """Punto de entrada. Devuelve el código de salida del programa."""
    analizador = crear_analizador()
    try:
        args = analizador.parse_args(argv)
        if args.orden is None:
            raise ArgumentoInvalido("falta la orden ({})".format(
                ", ".join(ORDENES)))
        puerto, unidad, timeout = validar_opciones(args)
        # La petición se construye (y valida) antes de conectar: un argumento
        # fuera de rango no debe generar tráfico de red.
        _, construir = ORDENES[args.orden]
        peticion = construir(args)
    except (ArgumentoInvalido, ErrorArgumento) as error:
        print("ARGUMENTO INVALIDO: {}".format(error))
        return SALIDA_ARGUMENTO_INVALIDO

    cliente = ClienteModbusTCP(args.ip, puerto, unidad=unidad,
                               timeout=timeout, traza=args.traza)
    try:
        with cliente:
            resultado = cliente.ejecutar(peticion)
    except ExcepcionModbus as error:
        print("EXCEPCION 0x{:02X} {}".format(error.codigo, error.nombre))
        return SALIDA_EXCEPCION_MODBUS
    except ErrorTimeout:
        print("TIMEOUT")
        return SALIDA_TIMEOUT
    except ErrorConexion as error:
        print("ERROR DE CONEXION: {}".format(error))
        return SALIDA_ERROR_CONEXION
    except ErrorProtocolo as error:
        print("ERROR DE PROTOCOLO: {}".format(error))
        return SALIDA_ERROR_PROTOCOLO
    except ErrorArgumento as error:
        print("ARGUMENTO INVALIDO: {}".format(error))
        return SALIDA_ARGUMENTO_INVALIDO

    imprimir_resultado(peticion, resultado)
    return SALIDA_OK


if __name__ == "__main__":
    sys.exit(main())
