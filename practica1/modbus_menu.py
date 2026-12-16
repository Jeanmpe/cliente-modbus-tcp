#!/usr/bin/env python3
"""
modbus_menu.py - Cliente Modbus TCP interactivo (menú en consola).

Ofrece las mismas operaciones que ``modbus_cli.py`` pero sin argumentos de
línea de órdenes: al abrirse muestra un menú, pregunta los datos de cada
operación y mantiene la conexión abierta entre peticiones.

Toda la lógica Modbus (tramas, conexión, validación de rangos y errores) está
en la biblioteca ``modbus_tcp``; este archivo solo se ocupa de la interacción
con el usuario. Las conversiones de texto a número se reutilizan de
``modbus_cli`` para que ambos clientes acepten exactamente los mismos formatos
(decimal, ``0x..``, negativos, ``on``/``off``, listas con comas o espacios).

Uso::

    python3 modbus_menu.py

o directamente el ejecutable generado con PyInstaller (ver ``README``).
"""

import os
import sys

# La biblioteca y el CLI están en la misma carpeta que este archivo.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modbus_tcp import (  # noqa: E402  (import tras ajustar sys.path)
    AUTOR,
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
from modbus_cli import (  # noqa: E402
    ArgumentoInvalido,
    entero,
    separar_lista,
    valor_coil,
)

IP_POR_DEFECTO = "127.0.0.1"
ANCHO = 64


# =============================================================================
# Conversores de las respuestas del usuario
# =============================================================================
# Cada conversor recibe el texto tecleado y devuelve el valor ya convertido,
# o lanza ArgumentoInvalido / ErrorArgumento con el motivo.

def lista_coils(texto):
    """``"1 0 1"`` o ``"1,0,1"`` -> ``[True, False, True]``."""
    return [valor_coil(v) for v in separar_lista(texto.split())]


def lista_enteros(texto):
    """``"10 0x0102 -1"`` o ``"10,0x0102,-1"`` -> ``[10, 258, -1]``."""
    return [entero(v) for v in separar_lista(texto.split())]


def entero_en_rango(minimo, maximo):
    """Crea un conversor que exige un entero dentro de ``[minimo, maximo]``."""
    def convertir(texto):
        valor = entero(texto)
        if not minimo <= valor <= maximo:
            raise ArgumentoInvalido("{} fuera de rango (permitido {}..{})"
                                    .format(valor, minimo, maximo))
        return valor
    return convertir


def ip_valida(texto):
    """IP o nombre de host. Se rechazan nombres mal formados (``"a..b"``),
    que harían fallar la resolución con un error que no es de red."""
    if any(c.isspace() for c in texto):
        raise ArgumentoInvalido("la IP no puede contener espacios")
    try:
        texto.encode("idna")
    except UnicodeError:
        raise ArgumentoInvalido(
            "'{}' no es una IP ni un nombre valido".format(texto)) from None
    return texto


def timeout_valido(texto):
    """Segundos de espera: número real mayor que 0."""
    try:
        valor = float(texto)
    except ValueError:
        raise ArgumentoInvalido(
            "'{}' no es un numero".format(texto)) from None
    if not valor > 0:
        raise ArgumentoInvalido("el timeout debe ser mayor que 0")
    return valor


# =============================================================================
# Operaciones del menú
# =============================================================================
# Cada operación es (texto del menú, clase de la petición, campos a preguntar).
# Los valores de los campos se pasan a la clase en el mismo orden, p. ej.
# LeerCoils(direccion, cantidad). Añadir una operación = añadir una línea.

DIRECCION = ("Direccion inicial", entero)

OPERACIONES = [
    ("Leer coils                  (FC01)", LeerCoils,
     [DIRECCION, ("Cantidad (1-2000)", entero)]),
    ("Leer entradas discretas     (FC02)", LeerEntradasDiscretas,
     [DIRECCION, ("Cantidad (1-2000)", entero)]),
    ("Leer holding registers      (FC03)", LeerHoldingRegisters,
     [DIRECCION, ("Cantidad (1-125)", entero)]),
    ("Leer input registers        (FC04)", LeerInputRegisters,
     [DIRECCION, ("Cantidad (1-125)", entero)]),
    ("Escribir un coil            (FC05)", EscribirCoil,
     [("Direccion", entero), ("Valor (1/0, on/off)", valor_coil)]),
    ("Escribir un registro        (FC06)", EscribirRegistro,
     [("Direccion", entero), ("Valor (-32768..65535)", entero)]),
    ("Escribir varios coils       (FC0F)", EscribirCoils,
     [DIRECCION, ("Valores (ej. 1 0 1 1)", lista_coils)]),
    ("Escribir varios registros   (FC10)", EscribirRegistros,
     [DIRECCION, ("Valores (ej. 10 0x0102 -5)", lista_enteros)]),
    ("Leer/escribir registros     (FC17)", LeerEscribirRegistros,
     [("Direccion de lectura", entero), ("Cantidad a leer (1-125)", entero),
      ("Direccion de escritura", entero),
      ("Valores a escribir (ej. 255 255)", lista_enteros)]),
]


# =============================================================================
# Entrada por teclado
# =============================================================================

def pedir(pregunta, convertir, actual=None):
    """Pregunta un dato hasta que el usuario escribe uno válido.

    Args:
        pregunta: texto que se muestra.
        convertir: conversor del texto al valor.
        actual: valor que se conserva si el usuario pulsa Enter sin escribir.

    Returns:
        El valor convertido, ``actual`` si se pulsa Enter y hay valor actual,
        o ``None`` si se pulsa Enter sin valor actual (cancelar).
    """
    sufijo = " [{}]".format(actual) if actual is not None else ""
    while True:
        texto = input("  {}{}: ".format(pregunta, sufijo)).strip()
        if not texto:
            return actual
        try:
            return convertir(texto)
        except (ArgumentoInvalido, ErrorArgumento) as error:
            print("  ARGUMENTO INVALIDO: {}  (vuelve a intentarlo)"
                  .format(error))


def pausa():
    input("\nPulsa Enter para volver al menu...")


# =============================================================================
# Presentación
# =============================================================================

def mostrar_menu(cliente):
    estado = "conectado" if cliente.conectado else "desconectado"
    print()
    print("=" * ANCHO)
    print(" CLIENTE MODBUS TCP INTERACTIVO")
    print(" Autor: {}".format(AUTOR))
    print("=" * ANCHO)
    print(" Servidor {}:{} | Unidad {} | Timeout {:g} s | Traza {} | {}"
          .format(cliente.ip, cliente.puerto, cliente.unidad,
                  cliente.timeout, "ON" if cliente.traza else "OFF", estado))
    print("-" * ANCHO)
    for numero, (titulo, _, _) in enumerate(OPERACIONES, start=1):
        print("  {}. {}".format(numero, titulo))
    print("-" * ANCHO)
    print("  C. Configurar conexion (IP, puerto, unidad, timeout)")
    print("  T. Activar/desactivar traza de tramas TX/RX")
    print("  0. Salir")
    print("=" * ANCHO)


def mostrar_resultado(peticion, resultado):
    """Muestra el resultado de una petición correcta en forma de tabla."""
    if isinstance(peticion, LecturaBits):
        print("  {:>9}  {}".format("Direccion", "Valor"))
        for desplazamiento, bit in enumerate(resultado):
            print("  {:>9}  {}".format(peticion.direccion + desplazamiento,
                                       int(bit)))
    elif isinstance(peticion, LecturaRegistros):
        # Lecturas de registros (03, 04) y combinada (17).
        print("  {:>9}  {:>9}  {:>9}  {}".format(
            "Direccion", "Sin signo", "Con signo", "Hex"))
        for desplazamiento, registro in enumerate(resultado):
            print("  {:>9}  {:>9}  {:>9}  0x{:04X}".format(
                peticion.direccion + desplazamiento, registro,
                con_signo(registro), registro))
    elif isinstance(peticion, EscribirCoil):
        direccion, valor = resultado   # valor = 0xFF00 (ON) o 0x0000 (OFF)
        print("OK: coil {} = {}".format(direccion,
                                        "ON" if valor else "OFF"))
    elif isinstance(peticion, EscribirRegistro):
        direccion, valor = resultado   # valor tal como viajó (16 bits)
        print("OK: registro {} = {} / {} (0x{:04X})".format(
            direccion, valor, con_signo(valor), valor))
    elif isinstance(peticion, (EscribirCoils, EscribirRegistros)):
        direccion, cantidad = resultado
        print("OK: {} valores escritos desde la direccion {}".format(
            cantidad, direccion))
    else:
        print("OK")


# =============================================================================
# Acciones
# =============================================================================

def ejecutar_operacion(cliente, titulo, clase, campos):
    """Pregunta los datos de una operación, la envía y muestra el resultado."""
    print("\n--- {} ---".format(" ".join(titulo.split())))
    print("  (deja un dato vacio y pulsa Enter para volver al menu)")
    valores = []
    for pregunta, convertir in campos:
        valor = pedir(pregunta, convertir)
        if valor is None:
            print("  Operacion cancelada.")
            return
        valores.append(valor)

    # La petición se construye (y valida rangos) antes de tocar la red.
    try:
        peticion = clase(*valores)
    except ErrorArgumento as error:
        print("ARGUMENTO INVALIDO: {}".format(error))
        return

    try:
        resultado = cliente.ejecutar(peticion)
    except ExcepcionModbus as error:
        print("EXCEPCION 0x{:02X} {}".format(error.codigo, error.nombre))
    except ErrorTimeout:
        print("TIMEOUT")
    except ErrorConexion as error:
        print("ERROR DE CONEXION: {}".format(error))
    except ErrorProtocolo as error:
        print("ERROR DE PROTOCOLO: {}".format(error))
    except ErrorArgumento as error:
        print("ARGUMENTO INVALIDO: {}".format(error))
    else:
        mostrar_resultado(peticion, resultado)


def configurar(cliente):
    """Pregunta los parámetros de conexión e intenta conectar."""
    print("\n--- Configuracion de la conexion ---")
    print("  (pulsa Enter para conservar el valor entre corchetes)")
    ip = pedir("IP del servidor", ip_valida, cliente.ip)
    puerto = pedir("Puerto TCP", entero_en_rango(1, 65535), cliente.puerto)
    unidad = pedir("Unit ID", entero_en_rango(0, 255), cliente.unidad)
    timeout = pedir("Timeout (segundos)", timeout_valido, cliente.timeout)

    # Los nuevos parámetros se aplican sobre una conexión nueva.
    cliente.cerrar()
    cliente.ip, cliente.puerto = ip, puerto
    cliente.unidad, cliente.timeout = unidad, timeout
    try:
        cliente.conectar()
        print("Conectado a {}:{}".format(ip, puerto))
    except ErrorConexion as error:
        print("ERROR DE CONEXION: {}".format(error))
        print("(la configuracion se guarda; se reintentara en la proxima "
              "operacion)")


def alternar_traza(cliente):
    cliente.traza = not cliente.traza
    print("Traza {}".format("activada" if cliente.traza else "desactivada"))


# =============================================================================
# Programa principal
# =============================================================================

def bucle(cliente):
    """Muestra el menú y atiende opciones hasta que el usuario sale."""
    configurar(cliente)
    while True:
        mostrar_menu(cliente)
        opcion = input("Opcion: ").strip().upper()
        if opcion == "0":
            return
        try:
            if opcion == "C":
                configurar(cliente)
            elif opcion == "T":
                alternar_traza(cliente)
            elif opcion.isdigit() and 1 <= int(opcion) <= len(OPERACIONES):
                ejecutar_operacion(cliente, *OPERACIONES[int(opcion) - 1])
            else:
                print("Opcion '{}' no valida.".format(opcion))
            pausa()
        except KeyboardInterrupt:
            # Ctrl+C dentro de una operación: se cancela y se vuelve al menú.
            print("\n  Operacion cancelada.")


def main():
    # La traza va a la salida estándar para que aparezca en orden con el
    # resto del texto del menú.
    cliente = ClienteModbusTCP(IP_POR_DEFECTO, salida_traza=sys.stdout)
    try:
        bucle(cliente)
    except (KeyboardInterrupt, EOFError):
        # Ctrl+C en el menú principal o fin de la entrada: salir sin traza
        # de error.
        print()
    finally:
        cliente.cerrar()
    print("Hasta luego.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
