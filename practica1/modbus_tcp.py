"""
modbus_tcp.py - Cliente Modbus TCP escrito a mano (Práctica 1).

Biblioteca cliente Modbus TCP construida exclusivamente con la biblioteca
estándar de Python (``socket`` y ``struct``). Cada trama se monta byte a byte
siguiendo el guion de la práctica:

    ADU Modbus TCP = Cabecera MBAP (7 bytes) + PDU (código de función + datos)

Organización del módulo
-----------------------
1. Excepciones: ``ErrorModbus`` es la base común; de ella derivan
   ``ExcepcionModbus`` (respuesta de excepción del servidor), ``ErrorTimeout``,
   ``ErrorConexion``, ``ErrorProtocolo`` y ``ErrorArgumento``.
2. Utilidades de codificación: complemento a 2 y (des)empaquetado de bits.
3. ``CabeceraMBAP``: construcción y análisis de los 7 bytes de cabecera.
4. Jerarquía de peticiones (una clase por función). Cada petición sabe
   construir su PDU (``pdu()``) y validar/interpretar la respuesta
   (``parsear_respuesta(datos)``)::

       PeticionModbus
       ├── LecturaBase                      (dirección + cantidad)
       │   ├── LecturaBits
       │   │   ├── LeerCoils                (01)
       │   │   └── LeerEntradasDiscretas    (02)
       │   └── LecturaRegistros
       │       ├── LeerHoldingRegisters     (03)
       │       ├── LeerInputRegisters       (04)
       │       └── LeerEscribirRegistros    (17)
       ├── EscrituraSimple                  (respuesta = eco exacto)
       │   ├── EscribirCoil                 (05)
       │   └── EscribirRegistro             (06)
       └── EscrituraMultiple                (respuesta = dirección + cantidad)
           ├── EscribirCoils                (0F)
           └── EscribirRegistros            (10)

5. ``ClienteModbusTCP``: gestiona el socket, numera las transacciones, envía
   la petición, recibe exactamente una trama completa y la valida. Ofrece
   además un método atajo por cada función (``leer_holding_registers``...).
6. Funciones atajo a nivel de módulo, que reciben el cliente como primer
   argumento y delegan en él.

Ejemplo de uso::

    >>> from modbus_tcp import ClienteModbusTCP, LeerHoldingRegisters
    >>> with ClienteModbusTCP("127.0.0.1", 5020, traza=True) as cliente:
    ...     cliente.leer_holding_registers(107, 3)
    ...     cliente.ejecutar(LeerHoldingRegisters(107, 3))
    ...     cliente.escribir_registro(1, -5)
"""

import socket
import struct
import sys
import time

AUTOR = "Jean Michael Pelayo Garcia"

__all__ = [
    "AUTOR",
    # Excepciones
    "ErrorModbus", "ExcepcionModbus", "ErrorTimeout", "ErrorConexion",
    "ErrorProtocolo", "ErrorArgumento", "NOMBRES_EXCEPCION",
    # Utilidades
    "a_complemento_a_2", "con_signo", "empaquetar_bits", "desempaquetar_bits",
    "formatear_hex",
    # Cabecera y peticiones
    "CabeceraMBAP", "PeticionModbus", "LecturaBase", "LecturaBits",
    "LecturaRegistros", "LeerCoils", "LeerEntradasDiscretas",
    "LeerHoldingRegisters", "LeerInputRegisters", "EscrituraSimple",
    "EscribirCoil", "EscribirRegistro", "EscrituraMultiple", "EscribirCoils",
    "EscribirRegistros", "LeerEscribirRegistros",
    # Cliente
    "ClienteModbusTCP",
    # Atajos
    "leer_coils", "leer_entradas_discretas", "leer_holding_registers",
    "leer_input_registers", "escribir_coil", "escribir_registro",
    "escribir_coils", "escribir_registros", "leer_escribir_registros",
]


# =============================================================================
# 1. Excepciones
# =============================================================================

#: Nombres normalizados de los códigos de excepción Modbus (tabla del guion).
NOMBRES_EXCEPCION = {
    0x01: "ILLEGAL FUNCTION",
    0x02: "ILLEGAL DATA ADDRESS",
    0x03: "ILLEGAL DATA VALUE",
    0x04: "SERVER DEVICE FAILURE",
    0x05: "ACKNOWLEDGE",
    0x06: "SERVER DEVICE BUSY",
    0x08: "MEMORY PARITY ERROR",
    0x0A: "GATEWAY PATH UNAVAILABLE",
    0x0B: "GATEWAY TARGET DEVICE FAILED TO RESPOND",
}


class ErrorModbus(Exception):
    """Clase base de todos los errores que lanza esta biblioteca.

    Permite capturar cualquier fallo de la comunicación Modbus con un único
    ``except ErrorModbus``.
    """


class ExcepcionModbus(ErrorModbus):
    """El servidor ha respondido con una PDU de excepción.

    La respuesta de excepción tiene 2 bytes: el código de función pedido con
    el bit 7 a 1 (función + 0x80) y el código de excepción. Recibirla indica
    que la red, TCP y la cabecera MBAP funcionan: el problema está en la PDU.

    Atributos:
        funcion: código de función de la petición original (sin el 0x80).
        codigo:  código de excepción devuelto por el servidor (0x01, 0x02...).
        nombre:  nombre normalizado del código (``"ILLEGAL DATA ADDRESS"``...).
    """

    def __init__(self, funcion, codigo):
        self.funcion = funcion
        self.codigo = codigo
        self.nombre = NOMBRES_EXCEPCION.get(codigo, "DESCONOCIDA")
        super().__init__(
            "EXCEPCION 0x{:02X} {} (funcion 0x{:02X})".format(
                codigo, self.nombre, funcion))


class ErrorTimeout(ErrorModbus):
    """El servidor no ha respondido dentro del tiempo de espera.

    Suele indicar una cabecera MBAP incorrecta (el servidor descarta la trama
    sin responder), un Unit ID que el servidor no atiende, o un servidor
    demasiado lento.
    """


class ErrorConexion(ErrorModbus):
    """No se ha podido establecer o mantener la conexión TCP con el servidor."""


class ErrorProtocolo(ErrorModbus):
    """La respuesta recibida no cumple el protocolo Modbus TCP.

    Ejemplos: Transaction ID o Protocol ID distintos de los esperados,
    Length imposible, código de función inesperado, número de bytes
    incoherente o eco de una escritura que no coincide con la petición.
    """


class ErrorArgumento(ErrorModbus, ValueError):
    """Un argumento de la petición está fuera del rango que admite Modbus.

    Se detecta localmente, antes de enviar nada. Hereda también de
    ``ValueError`` para integrarse con el código Python habitual.
    """


# =============================================================================
# 2. Utilidades de codificación
# =============================================================================

def _validar_entero(nombre, valor, minimo, maximo):
    """Comprueba que ``valor`` es un entero en ``[minimo, maximo]``.

    Se rechazan explícitamente los ``bool`` para evitar que ``True`` pase
    como dirección o cantidad 1 por accidente.

    Raises:
        ErrorArgumento: si el valor no es entero o está fuera de rango.
    """
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise ErrorArgumento(
            "{} debe ser un entero (recibido {!r})".format(nombre, valor))
    if not minimo <= valor <= maximo:
        raise ErrorArgumento("{} fuera de rango: {} (permitido {}..{})".format(
            nombre, valor, minimo, maximo))
    return valor


def a_complemento_a_2(valor):
    """Convierte un valor de registro a su representación de 16 bits sin signo.

    Admite tanto enteros sin signo (0..65535) como con signo en complemento
    a 2 (-32768..32767). Ejemplo: ``-5`` -> ``0xFFFB`` (viaja como ``FF FB``).

    Raises:
        ErrorArgumento: si el valor no cabe en 16 bits.
    """
    _validar_entero("valor de registro", valor, -32768, 65535)
    return valor & 0xFFFF


def con_signo(valor):
    """Interpreta un registro de 16 bits sin signo como entero con signo.

    Ejemplo: ``0xFFFB`` -> ``-5``; ``0x0003`` -> ``3``.
    """
    valor &= 0xFFFF
    return valor - 0x10000 if valor & 0x8000 else valor


def empaquetar_bits(bits):
    """Empaqueta una secuencia de bits en bytes según Modbus (funciones 01/0F).

    El primer bit va en el bit 0 (el de menos peso) del primer byte; el
    noveno, en el bit 0 del segundo byte. Los bits sobrantes del último byte
    se rellenan con 0.

    Ejemplo: ``[1,0,1,1,0,0,1,1,1,0]`` -> ``b'\\xCD\\x01'``.
    """
    resultado = bytearray((len(bits) + 7) // 8)
    for indice, bit in enumerate(bits):
        if bit:
            resultado[indice // 8] |= 1 << (indice % 8)
    return bytes(resultado)


def desempaquetar_bits(datos, cantidad):
    """Operación inversa de :func:`empaquetar_bits`.

    Devuelve una lista de ``cantidad`` booleanos, recorriendo cada byte del
    bit de menos peso (LSB) al de más peso (MSB). Los bits de relleno se
    ignoran.

    Ejemplo: ``desempaquetar_bits(b'\\x4D\\x03', 10)`` ->
    ``[True, False, True, True, False, False, True, False, True, True]``.
    """
    return [bool((datos[i // 8] >> (i % 8)) & 0x01) for i in range(cantidad)]


def formatear_hex(trama):
    """Representa una trama como bytes hexadecimales separados por espacios.

    Es el formato de la traza del guion: ``00 01 00 00 00 06 01 03 00 6B``.
    """
    return " ".join("{:02X}".format(b) for b in trama)


# =============================================================================
# 3. Cabecera MBAP
# =============================================================================

class CabeceraMBAP:
    """Cabecera MBAP (Modbus Application Protocol) de 7 bytes, big-endian.

    ======  ==============  ======  ==========================================
    Bytes   Campo           Tamaño  Contenido
    ======  ==============  ======  ==========================================
    0-1     Transaction ID  2       Empareja petición y respuesta
    2-3     Protocol ID     2       Siempre 0 (Modbus)
    4-5     Length          2       1 (Unit ID) + longitud de la PDU (<= 254)
    6       Unit ID         1       Equipo final detrás de una pasarela
    ======  ==============  ======  ==========================================
    """

    #: Formato ``struct``: dos ``unsigned short``, otro ``unsigned short`` y un
    #: ``unsigned char``, todo en big-endian (``>``).
    FORMATO = ">HHHB"
    TAMANO = struct.calcsize(FORMATO)   # 7 bytes
    PROTOCOLO_MODBUS = 0x0000
    LONGITUD_MINIMA = 2                 # Unit ID + código de función
    LONGITUD_MAXIMA = 254               # Unit ID + PDU de 253 bytes

    def __init__(self, transaccion, longitud, unidad=1,
                 protocolo=PROTOCOLO_MODBUS):
        """Crea una cabecera.

        Args:
            transaccion: Transaction ID (0..65535).
            longitud: campo Length = 1 + longitud de la PDU.
            unidad: Unit ID (0..255).
            protocolo: Protocol ID; 0 para Modbus.
        """
        self.transaccion = transaccion
        self.protocolo = protocolo
        self.longitud = longitud
        self.unidad = unidad

    @classmethod
    def para_pdu(cls, transaccion, pdu, unidad=1):
        """Construye la cabecera adecuada para enviar ``pdu``.

        Calcula ``Length`` como 1 (Unit ID) + número de bytes de la PDU.
        """
        return cls(transaccion, 1 + len(pdu), unidad)

    def empaquetar(self):
        """Devuelve los 7 bytes de la cabecera listos para enviar."""
        return struct.pack(self.FORMATO, self.transaccion, self.protocolo,
                           self.longitud, self.unidad)

    def __bytes__(self):
        return self.empaquetar()

    @classmethod
    def desempaquetar(cls, datos):
        """Analiza 7 bytes recibidos y devuelve la cabecera correspondiente.

        Raises:
            ErrorProtocolo: si no hay exactamente 7 bytes.
        """
        if len(datos) != cls.TAMANO:
            raise ErrorProtocolo(
                "cabecera MBAP de {} bytes (se esperaban {})".format(
                    len(datos), cls.TAMANO))
        transaccion, protocolo, longitud, unidad = struct.unpack(
            cls.FORMATO, datos)
        return cls(transaccion, longitud, unidad, protocolo)

    @property
    def longitud_pdu(self):
        """Bytes de PDU que siguen a la cabecera (``Length - 1``)."""
        return self.longitud - 1

    def validar(self):
        """Comprueba los campos que no dependen de la petición.

        Raises:
            ErrorProtocolo: si Protocol ID no es 0 o Length es imposible.
        """
        if self.protocolo != self.PROTOCOLO_MODBUS:
            raise ErrorProtocolo(
                "Protocol ID 0x{:04X} distinto de 0x0000".format(
                    self.protocolo))
        if not self.LONGITUD_MINIMA <= self.longitud <= self.LONGITUD_MAXIMA:
            raise ErrorProtocolo("Length {} fuera de rango ({}..{})".format(
                self.longitud, self.LONGITUD_MINIMA, self.LONGITUD_MAXIMA))

    def __repr__(self):
        return ("CabeceraMBAP(transaccion={}, protocolo={}, longitud={}, "
                "unidad={})".format(self.transaccion, self.protocolo,
                                    self.longitud, self.unidad))


# =============================================================================
# 4. Peticiones (una clase por función Modbus)
# =============================================================================

class PeticionModbus:
    """Clase base de todas las peticiones Modbus.

    Cada subclase define ``CODIGO_FUNCION`` e implementa:

    * ``_datos_peticion()``: bytes de la PDU que siguen al código de función.
    * ``parsear_respuesta(datos)``: valida los bytes de la respuesta que
      siguen al código de función y devuelve el resultado útil.

    Los argumentos se validan en el constructor, de modo que una petición
    mal formada se rechaza antes de abrir ninguna conexión.
    """

    CODIGO_FUNCION = None
    NOMBRE = "Peticion Modbus"

    def pdu(self):
        """Devuelve la PDU completa: código de función + datos."""
        return bytes([self.CODIGO_FUNCION]) + self._datos_peticion()

    def _datos_peticion(self):
        """Bytes de datos de la petición (sin el código de función)."""
        raise NotImplementedError(
            "{} debe implementar _datos_peticion()".format(
                type(self).__name__))

    def parsear_respuesta(self, datos):
        """Interpreta los datos de la respuesta (sin el código de función).

        Raises:
            ErrorProtocolo: si la respuesta no corresponde a la petición.
        """
        raise NotImplementedError(
            "{} debe implementar parsear_respuesta()".format(
                type(self).__name__))

    @staticmethod
    def _exigir_longitud(datos, esperada, descripcion="respuesta"):
        """Lanza ``ErrorProtocolo`` si ``datos`` no mide ``esperada`` bytes."""
        if len(datos) != esperada:
            raise ErrorProtocolo(
                "{} con {} bytes de datos (se esperaban {})".format(
                    descripcion, len(datos), esperada))

    def __repr__(self):
        atributos = ", ".join(
            "{}={!r}".format(k, v) for k, v in vars(self).items())
        return "{}({})".format(type(self).__name__, atributos)


# ---------------------------------------------------------------------------
# Lecturas: 01, 02, 03, 04 (y la respuesta de la 17)
# ---------------------------------------------------------------------------

class LecturaBase(PeticionModbus):
    """Base común de las lecturas: dirección inicial + cantidad.

    Petición:  función | dirección (2 B) | cantidad (2 B)
    Respuesta: función | número de bytes N (1 B) | N bytes de datos

    Las subclases fijan ``CANTIDAD_MAXIMA`` y definen cuántos bytes de datos
    se esperan (``_bytes_esperados``) y cómo se decodifican (``_decodificar``).
    """

    CANTIDAD_MAXIMA = None

    def __init__(self, direccion, cantidad):
        self.direccion = _validar_entero("direccion", direccion, 0, 0xFFFF)
        self.cantidad = _validar_entero(
            "cantidad", cantidad, 1, self.CANTIDAD_MAXIMA)

    def _datos_peticion(self):
        return struct.pack(">HH", self.direccion, self.cantidad)

    def _bytes_esperados(self):
        """Número de bytes de datos (N) que debe traer la respuesta."""
        raise NotImplementedError

    def _decodificar(self, valores):
        """Convierte los N bytes de datos en el resultado de la lectura."""
        raise NotImplementedError

    def parsear_respuesta(self, datos):
        """Valida el número de bytes y decodifica los valores leídos."""
        if len(datos) < 1:
            raise ErrorProtocolo("respuesta sin campo 'numero de bytes'")
        numero_bytes = datos[0]
        esperados = self._bytes_esperados()
        if numero_bytes != esperados:
            raise ErrorProtocolo(
                "numero de bytes {} (se esperaban {})".format(
                    numero_bytes, esperados))
        valores = datos[1:]
        self._exigir_longitud(valores, numero_bytes, "respuesta de lectura")
        return self._decodificar(valores)


class LecturaBits(LecturaBase):
    """Lectura de bits (coils o entradas discretas) empaquetados en bytes.

    Devuelve una lista de ``bool`` (``True`` == 1, ``False`` == 0).
    """

    CANTIDAD_MAXIMA = 2000   # 2000 / 8 = 250 bytes de datos

    def _bytes_esperados(self):
        return (self.cantidad + 7) // 8

    def _decodificar(self, valores):
        return desempaquetar_bits(valores, self.cantidad)


class LecturaRegistros(LecturaBase):
    """Lectura de registros de 16 bits (big-endian).

    Devuelve una lista de enteros sin signo (0..65535). Para obtener el valor
    con signo de un registro, usar :func:`con_signo`.
    """

    CANTIDAD_MAXIMA = 125    # 125 * 2 = 250 bytes de datos

    def _bytes_esperados(self):
        return 2 * self.cantidad

    def _decodificar(self, valores):
        return list(struct.unpack(">{}H".format(self.cantidad), valores))


class LeerCoils(LecturaBits):
    """Función 01 · Read Coils (tabla 0:xxxx, lectura/escritura)."""

    CODIGO_FUNCION = 0x01
    NOMBRE = "Read Coils"


class LeerEntradasDiscretas(LecturaBits):
    """Función 02 · Read Discrete Inputs (tabla 1:xxxx, solo lectura)."""

    CODIGO_FUNCION = 0x02
    NOMBRE = "Read Discrete Inputs"


class LeerHoldingRegisters(LecturaRegistros):
    """Función 03 · Read Holding Registers (tabla 4:xxxx)."""

    CODIGO_FUNCION = 0x03
    NOMBRE = "Read Holding Registers"


class LeerInputRegisters(LecturaRegistros):
    """Función 04 · Read Input Registers (tabla 3:xxxx, solo lectura)."""

    CODIGO_FUNCION = 0x04
    NOMBRE = "Read Input Registers"


# ---------------------------------------------------------------------------
# Escrituras de un solo elemento: 05 y 06 (respuesta = eco exacto)
# ---------------------------------------------------------------------------

class EscrituraSimple(PeticionModbus):
    """Base de las escrituras de un elemento.

    Petición:  función | dirección (2 B) | valor (2 B)
    Respuesta: eco exacto de la petición.

    ``parsear_respuesta`` devuelve la tupla ``(direccion, valor)`` confirmada
    por el servidor, con el valor tal como viajó en la trama (16 bits).
    """

    def __init__(self, direccion, valor_trama):
        self.direccion = _validar_entero("direccion", direccion, 0, 0xFFFF)
        self.valor_trama = valor_trama

    def _datos_peticion(self):
        return struct.pack(">HH", self.direccion, self.valor_trama)

    def parsear_respuesta(self, datos):
        esperado = self._datos_peticion()
        self._exigir_longitud(datos, len(esperado), "eco de escritura")
        if datos != esperado:
            raise ErrorProtocolo(
                "el eco no coincide con la peticion (enviado {}, recibido {})"
                .format(formatear_hex(esperado), formatear_hex(datos)))
        return self.direccion, self.valor_trama


class EscribirCoil(EscrituraSimple):
    """Función 05 · Write Single Coil.

    En la trama, ON se codifica como ``0xFF00`` y OFF como ``0x0000``
    (ON **no** es 1). Se aceptan ``True``/``False``, ``1``/``0`` y también
    los propios ``0xFF00``/``0x0000``.
    """

    CODIGO_FUNCION = 0x05
    NOMBRE = "Write Single Coil"
    ON = 0xFF00
    OFF = 0x0000

    def __init__(self, direccion, valor):
        self.estado = self.normalizar_estado(valor)
        super().__init__(direccion, self.ON if self.estado else self.OFF)

    @classmethod
    def normalizar_estado(cls, valor):
        """Convierte un valor de coil admitido en ``bool``.

        Raises:
            ErrorArgumento: si el valor no representa ON ni OFF.
        """
        if isinstance(valor, bool):
            return valor
        if isinstance(valor, int) and valor in (0, 1, cls.ON):
            return valor != 0
        raise ErrorArgumento(
            "valor de coil invalido: {!r} (usar 0/1, False/True)".format(
                valor))


class EscribirRegistro(EscrituraSimple):
    """Función 06 · Write Single Register.

    Admite valores sin signo (0..65535) o con signo (-32768..32767); los
    negativos se envían en complemento a 2 (-5 -> ``FF FB``).
    """

    CODIGO_FUNCION = 0x06
    NOMBRE = "Write Single Register"

    def __init__(self, direccion, valor):
        self.valor = valor
        super().__init__(direccion, a_complemento_a_2(valor))


# ---------------------------------------------------------------------------
# Escrituras de varios elementos: 0F y 10
# ---------------------------------------------------------------------------

class EscrituraMultiple(PeticionModbus):
    """Base de las escrituras de varios elementos.

    Petición:  función | dirección (2 B) | cantidad (2 B) | N (1 B) | N bytes
    Respuesta: función | dirección (2 B) | cantidad (2 B)

    El número de bytes N va entre la cantidad y los valores. La respuesta
    solo confirma la dirección y la cantidad escritas; ``parsear_respuesta``
    comprueba que coinciden con las pedidas y devuelve ``(direccion,
    cantidad)``.
    """

    CANTIDAD_MAXIMA = None

    def __init__(self, direccion, valores):
        self.direccion = _validar_entero("direccion", direccion, 0, 0xFFFF)
        try:
            self.valores = list(valores)
        except TypeError:
            raise ErrorArgumento(
                "valores debe ser una secuencia (recibido {!r})".format(
                    valores)) from None
        self.cantidad = _validar_entero(
            "numero de valores", len(self.valores), 1, self.CANTIDAD_MAXIMA)
        self._datos = self._codificar_valores()

    def _codificar_valores(self):
        """Devuelve los N bytes que representan los valores a escribir."""
        raise NotImplementedError

    def _datos_peticion(self):
        return struct.pack(">HHB", self.direccion, self.cantidad,
                           len(self._datos)) + self._datos

    def parsear_respuesta(self, datos):
        self._exigir_longitud(datos, 4, "confirmacion de escritura multiple")
        direccion, cantidad = struct.unpack(">HH", datos)
        if (direccion, cantidad) != (self.direccion, self.cantidad):
            raise ErrorProtocolo(
                "confirmacion de direccion {} y cantidad {} (se pidieron {} "
                "y {})".format(direccion, cantidad, self.direccion,
                               self.cantidad))
        return direccion, cantidad


class EscribirCoils(EscrituraMultiple):
    """Función 0F (15) · Write Multiple Coils.

    Los bits se empaquetan como en la función 01 (LSB primero).
    """

    CODIGO_FUNCION = 0x0F
    NOMBRE = "Write Multiple Coils"
    CANTIDAD_MAXIMA = 1968   # (253 - 6) // 1 bytes -> 246 * 8 bits

    def _codificar_valores(self):
        bits = [EscribirCoil.normalizar_estado(v) for v in self.valores]
        return empaquetar_bits(bits)


class EscribirRegistros(EscrituraMultiple):
    """Función 10 (16) · Write Multiple Registers.

    Cada registro ocupa 2 bytes big-endian; los negativos se codifican en
    complemento a 2.
    """

    CODIGO_FUNCION = 0x10
    NOMBRE = "Write Multiple Registers"
    CANTIDAD_MAXIMA = 123    # 246 bytes de datos / 2

    def _codificar_valores(self):
        registros = [a_complemento_a_2(v) for v in self.valores]
        return struct.pack(">{}H".format(len(registros)), *registros)


# ---------------------------------------------------------------------------
# Función combinada: 17
# ---------------------------------------------------------------------------

class LeerEscribirRegistros(LecturaRegistros):
    """Función 17 (23) · Read/Write Multiple Registers.

    Escribe un bloque de holding registers y lee otro en la misma
    transacción; el servidor escribe primero y lee después.

    Petición:  función | dir. lectura (2) | cant. lectura (2) |
               dir. escritura (2) | cant. escritura (2) | N (1) | valores (N)
    Respuesta: función | N (1) | valores leídos (N)

    La respuesta es idéntica a la de la función 03, por eso hereda de
    ``LecturaRegistros`` (``direccion``/``cantidad`` son los de lectura).
    """

    CODIGO_FUNCION = 0x17
    NOMBRE = "Read/Write Multiple Registers"
    CANTIDAD_ESCRITURA_MAXIMA = 121

    def __init__(self, direccion_lectura, cantidad_lectura,
                 direccion_escritura, valores):
        super().__init__(direccion_lectura, cantidad_lectura)
        self.direccion_escritura = _validar_entero(
            "direccion de escritura", direccion_escritura, 0, 0xFFFF)
        try:
            valores = list(valores)
        except TypeError:
            raise ErrorArgumento(
                "valores debe ser una secuencia (recibido {!r})".format(
                    valores)) from None
        _validar_entero("numero de valores a escribir", len(valores), 1,
                        self.CANTIDAD_ESCRITURA_MAXIMA)
        self.valores = valores
        self._registros = [a_complemento_a_2(v) for v in valores]

    @property
    def direccion_lectura(self):
        return self.direccion

    @property
    def cantidad_lectura(self):
        return self.cantidad

    @property
    def cantidad_escritura(self):
        return len(self._registros)

    def _datos_peticion(self):
        n = self.cantidad_escritura
        return struct.pack(">HHHHB{}H".format(n), self.direccion,
                           self.cantidad, self.direccion_escritura, n, 2 * n,
                           *self._registros)


# =============================================================================
# 5. Cliente Modbus TCP
# =============================================================================

class ClienteModbusTCP:
    """Cliente Modbus TCP: transporte, numeración de transacciones y errores.

    Uso típico::

        cliente = ClienteModbusTCP()
        cliente.conectar("127.0.0.1", 5020)
        valores = cliente.ejecutar(LeerHoldingRegisters(107, 3))
        cliente.cerrar()

    o como gestor de contexto::

        with ClienteModbusTCP("127.0.0.1", 5020) as cliente:
            cliente.leer_holding_registers(107, 3)

    Tras un timeout o un error de protocolo el flujo TCP puede haber quedado
    desincronizado (una respuesta tardía o a medias), así que el cliente
    cierra el socket y vuelve a conectar automáticamente en la siguiente
    petición. Una ``ExcepcionModbus`` no afecta a la conexión.
    """

    PUERTO_POR_DEFECTO = 502
    TIMEOUT_POR_DEFECTO = 3.0
    UNIDAD_POR_DEFECTO = 1

    def __init__(self, ip=None, puerto=PUERTO_POR_DEFECTO,
                 unidad=UNIDAD_POR_DEFECTO, timeout=TIMEOUT_POR_DEFECTO,
                 traza=False, salida_traza=None):
        """Configura el cliente (no abre la conexión todavía).

        Args:
            ip: dirección del servidor. Puede indicarse aquí o en
                :meth:`conectar`.
            puerto: puerto TCP (502 estándar; 5020 en el simulador en Linux).
            unidad: Unit ID por defecto de las peticiones (0..255).
            timeout: segundos máximos de espera de cada respuesta.
            traza: si es ``True``, imprime cada trama enviada (``TX:``) y
                recibida (``RX:``) en hexadecimal.
            salida_traza: flujo donde se escribe la traza (por defecto
                ``sys.stderr``, para no mezclarla con la salida del programa).
        """
        self.ip = ip
        self.puerto = puerto
        self.unidad = _validar_entero("unidad", unidad, 0, 255)
        self.timeout = timeout
        self.traza = traza
        self.salida_traza = salida_traza
        self._socket = None
        self._transaccion = 0

    # ----------------------------------------------------------- conexión --

    def conectar(self, ip=None, puerto=None, timeout=None):
        """Abre la conexión TCP con el servidor.

        Los argumentos omitidos conservan el valor configurado previamente.
        Devuelve el propio cliente para poder encadenar llamadas.

        Raises:
            ErrorConexion: si no se puede establecer la conexión.
        """
        if ip is not None:
            self.ip = ip
        if puerto is not None:
            self.puerto = puerto
        if timeout is not None:
            self.timeout = timeout
        if self.ip is None:
            raise ErrorConexion("no se ha indicado la IP del servidor")

        self.cerrar()
        try:
            sock = socket.create_connection((self.ip, self.puerto),
                                            timeout=self.timeout)
        except socket.timeout:
            raise ErrorConexion(
                "tiempo agotado al conectar con {}:{}".format(
                    self.ip, self.puerto)) from None
        except OSError as error:
            raise ErrorConexion("no se puede conectar con {}:{} ({})".format(
                self.ip, self.puerto, self._describir(error))) from None
        # Modbus intercambia tramas pequeñas: se desactiva Nagle para enviar
        # cada petición inmediatamente.
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self._socket = sock
        return self

    def cerrar(self):
        """Cierra la conexión si está abierta. Es seguro llamarlo varias veces."""
        if self._socket is not None:
            try:
                self._socket.close()
            finally:
                self._socket = None

    @property
    def conectado(self):
        """``True`` si hay un socket abierto con el servidor."""
        return self._socket is not None

    def __enter__(self):
        if not self.conectado:
            self.conectar()
        return self

    def __exit__(self, tipo, valor, traza):
        self.cerrar()
        return False

    def __del__(self):
        try:
            self.cerrar()
        except Exception:
            pass

    # ---------------------------------------------------------- ejecución --

    def ejecutar(self, peticion, unidad=None):
        """Envía una petición y devuelve el resultado ya interpretado.

        Pasos: numera la transacción, monta MBAP + PDU, envía con
        ``sendall()``, lee exactamente una trama de respuesta, valida la
        cabecera y la PDU y delega en ``peticion.parsear_respuesta``.

        Args:
            peticion: instancia de una subclase de :class:`PeticionModbus`.
            unidad: Unit ID para esta petición (por defecto, el del cliente).

        Returns:
            Lo que devuelva ``peticion.parsear_respuesta`` (lista de valores
            en las lecturas, confirmación en las escrituras).

        Raises:
            ExcepcionModbus, ErrorTimeout, ErrorConexion, ErrorProtocolo.
        """
        if not isinstance(peticion, PeticionModbus):
            raise ErrorArgumento(
                "se esperaba una PeticionModbus (recibido {!r})".format(
                    peticion))
        unidad = self.unidad if unidad is None else _validar_entero(
            "unidad", unidad, 0, 255)
        if self._socket is None:
            self.conectar()

        transaccion = self._siguiente_transaccion()
        pdu = peticion.pdu()
        cabecera = CabeceraMBAP.para_pdu(transaccion, pdu, unidad)
        trama = cabecera.empaquetar() + pdu

        try:
            self._enviar(trama)
            cabecera_rx, pdu_rx = self._recibir_trama()
            self._validar_cabecera(cabecera_rx, transaccion, unidad)
            return self._procesar_pdu(peticion, pdu_rx)
        except (ErrorTimeout, ErrorProtocolo, ErrorConexion):
            # El flujo puede estar desincronizado: se descarta la conexión y
            # se reabrirá en la próxima petición.
            self.cerrar()
            raise

    def _siguiente_transaccion(self):
        """Incrementa el Transaction ID (1..65535, y vuelta a 1)."""
        self._transaccion = self._transaccion % 0xFFFF + 1
        return self._transaccion

    def _enviar(self, trama):
        self._trazar("TX", trama)
        try:
            self._socket.sendall(trama)
        except socket.timeout:
            raise ErrorTimeout("tiempo agotado al enviar la peticion") from None
        except OSError as error:
            raise ErrorConexion("error al enviar ({})".format(
                self._describir(error))) from None

    def _recibir_trama(self):
        """Lee una trama completa: 7 bytes de MBAP y después Length - 1.

        TCP es un flujo de bytes: una respuesta puede llegar partida en varios
        ``recv()``. Por eso se lee primero la cabecera, se extrae Length y se
        reciben exactamente los bytes restantes. Todo con un plazo global
        igual al timeout del cliente.
        """
        limite = time.monotonic() + self.timeout if self.timeout else None
        bruto_cabecera = self._recibir_exacto(CabeceraMBAP.TAMANO, limite)
        cabecera = CabeceraMBAP.desempaquetar(bruto_cabecera)
        try:
            cabecera.validar()
        except ErrorProtocolo:
            self._trazar("RX", bruto_cabecera)
            raise
        pdu = self._recibir_exacto(cabecera.longitud_pdu, limite)
        self._trazar("RX", bruto_cabecera + pdu)
        return cabecera, pdu

    def _recibir_exacto(self, n, limite):
        """Recibe exactamente ``n`` bytes o lanza el error correspondiente."""
        datos = bytearray()
        while len(datos) < n:
            if limite is not None:
                restante = limite - time.monotonic()
                if restante <= 0:
                    raise ErrorTimeout(self._mensaje_timeout(datos, n))
                self._socket.settimeout(restante)
            try:
                bloque = self._socket.recv(n - len(datos))
            except socket.timeout:
                raise ErrorTimeout(self._mensaje_timeout(datos, n)) from None
            except OSError as error:
                raise ErrorConexion("error al recibir ({})".format(
                    self._describir(error))) from None
            if not bloque:
                raise ErrorConexion(
                    "el servidor ha cerrado la conexion" +
                    (" a mitad de trama" if datos else ""))
            datos.extend(bloque)
        return bytes(datos)

    def _mensaje_timeout(self, recibidos, esperados):
        if recibidos:
            return "respuesta incompleta: {} de {} bytes en {} s".format(
                len(recibidos), esperados, self.timeout)
        return "sin respuesta del servidor en {} s".format(self.timeout)

    @staticmethod
    def _validar_cabecera(cabecera, transaccion, unidad):
        """Comprueba que la respuesta corresponde a la petición enviada."""
        if cabecera.transaccion != transaccion:
            raise ErrorProtocolo(
                "Transaction ID {} en la respuesta (se envio {})".format(
                    cabecera.transaccion, transaccion))
        if cabecera.unidad != unidad:
            raise ErrorProtocolo(
                "Unit ID {} en la respuesta (se envio {})".format(
                    cabecera.unidad, unidad))

    @staticmethod
    def _procesar_pdu(peticion, pdu):
        """Separa respuesta normal, excepción o código de función inesperado."""
        funcion = pdu[0]
        if funcion == peticion.CODIGO_FUNCION:
            return peticion.parsear_respuesta(pdu[1:])
        if funcion == peticion.CODIGO_FUNCION | 0x80:
            if len(pdu) != 2:
                raise ErrorProtocolo(
                    "respuesta de excepcion de {} bytes (se esperaban 2)"
                    .format(len(pdu)))
            raise ExcepcionModbus(peticion.CODIGO_FUNCION, pdu[1])
        raise ErrorProtocolo(
            "codigo de funcion 0x{:02X} en la respuesta (se envio 0x{:02X})"
            .format(funcion, peticion.CODIGO_FUNCION))

    def _trazar(self, sentido, trama):
        if self.traza:
            salida = self.salida_traza or sys.stderr
            print("{}: {}".format(sentido, formatear_hex(trama)), file=salida)
            salida.flush()

    @staticmethod
    def _describir(error):
        return error.strerror or str(error) or type(error).__name__

    # ------------------------------------------------- atajos (métodos) ---

    def leer_coils(self, direccion, cantidad):
        """FC01: devuelve ``cantidad`` coils desde ``direccion`` (bools)."""
        return self.ejecutar(LeerCoils(direccion, cantidad))

    def leer_entradas_discretas(self, direccion, cantidad):
        """FC02: devuelve ``cantidad`` entradas discretas (bools)."""
        return self.ejecutar(LeerEntradasDiscretas(direccion, cantidad))

    def leer_holding_registers(self, direccion, cantidad):
        """FC03: devuelve ``cantidad`` holding registers (sin signo)."""
        return self.ejecutar(LeerHoldingRegisters(direccion, cantidad))

    def leer_input_registers(self, direccion, cantidad):
        """FC04: devuelve ``cantidad`` input registers (sin signo)."""
        return self.ejecutar(LeerInputRegisters(direccion, cantidad))

    def escribir_coil(self, direccion, valor):
        """FC05: escribe una coil (True/1 = ON, False/0 = OFF)."""
        return self.ejecutar(EscribirCoil(direccion, valor))

    def escribir_registro(self, direccion, valor):
        """FC06: escribe un registro (-32768..65535)."""
        return self.ejecutar(EscribirRegistro(direccion, valor))

    def escribir_coils(self, direccion, valores):
        """FC0F: escribe varias coils consecutivas desde ``direccion``."""
        return self.ejecutar(EscribirCoils(direccion, valores))

    def escribir_registros(self, direccion, valores):
        """FC10: escribe varios registros consecutivos desde ``direccion``."""
        return self.ejecutar(EscribirRegistros(direccion, valores))

    def leer_escribir_registros(self, direccion_lectura, cantidad_lectura,
                                direccion_escritura, valores):
        """FC17: escribe ``valores`` y después lee ``cantidad_lectura``."""
        return self.ejecutar(LeerEscribirRegistros(
            direccion_lectura, cantidad_lectura, direccion_escritura, valores))

    def __repr__(self):
        estado = "conectado" if self.conectado else "desconectado"
        return "ClienteModbusTCP({}:{}, unidad={}, {})".format(
            self.ip, self.puerto, self.unidad, estado)


# =============================================================================
# 6. Funciones atajo a nivel de módulo
# =============================================================================

def leer_coils(cliente, direccion, cantidad):
    """FC01 con el cliente indicado. Equivale a ``cliente.leer_coils``."""
    return cliente.leer_coils(direccion, cantidad)


def leer_entradas_discretas(cliente, direccion, cantidad):
    """FC02 con el cliente indicado."""
    return cliente.leer_entradas_discretas(direccion, cantidad)


def leer_holding_registers(cliente, direccion, cantidad):
    """FC03 con el cliente indicado."""
    return cliente.leer_holding_registers(direccion, cantidad)


def leer_input_registers(cliente, direccion, cantidad):
    """FC04 con el cliente indicado."""
    return cliente.leer_input_registers(direccion, cantidad)


def escribir_coil(cliente, direccion, valor):
    """FC05 con el cliente indicado."""
    return cliente.escribir_coil(direccion, valor)


def escribir_registro(cliente, direccion, valor):
    """FC06 con el cliente indicado."""
    return cliente.escribir_registro(direccion, valor)


def escribir_coils(cliente, direccion, valores):
    """FC0F con el cliente indicado."""
    return cliente.escribir_coils(direccion, valores)


def escribir_registros(cliente, direccion, valores):
    """FC10 con el cliente indicado."""
    return cliente.escribir_registros(direccion, valores)


def leer_escribir_registros(cliente, direccion_lectura, cantidad_lectura,
                            direccion_escritura, valores):
    """FC17 con el cliente indicado."""
    return cliente.leer_escribir_registros(
        direccion_lectura, cantidad_lectura, direccion_escritura, valores)
