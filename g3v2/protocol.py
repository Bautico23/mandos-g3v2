"""Trama del protocolo KeyLinker (codificar / decodificar).

Port a Python de `crates/voltgeist-protocol/src/keylinker.rs` del proyecto
x20ctl / Voltgeist (https://github.com/AmjadAAYD/x20ctl), GPL-3.0-or-later.
Por eso este proyecto también es GPL-3.0-or-later.

OJO: el formato está verificado en mandos EasySMX (misma familia KeyLinker).
En el Machenike G3 V2 todavía NO está verificado. Hay que confirmarlo con
`python -m g3v2 gatt` y con una captura de Keylinker antes de escribir nada.

Trama sin cifrar (máx. 20 bytes):
    [opcode][length][serial][nonce][payload...][crc8]
y luego se "revuelve" (scramble) con dos claves fijas antes de enviarla.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

MAX_PACKET = 20
FRAME_OVERHEAD = 5
CRC_POLY = 0xEB

SEND_DATA_KEY = bytes([51, 99, 157, 121, 242, 219, 162, 26, 170, 33, 139, 232, 116, 211, 88])
SERIAL_KEY = bytes([
    161, 82, 213, 163, 245, 137, 246, 143, 240, 157, 72, 147, 234, 52, 49, 186, 195, 77, 198, 235,
    73, 96, 216, 163, 218, 42, 83, 141, 244, 97, 24, 191, 174, 215, 111, 81, 228, 160, 217, 146,
])

# GATT (BLE). Variante principal KeyLinker y variante "KRLY".
CONFIG_SERVICE = "d7f010e0-660d-46e9-96c3-19c4148bdab5"
CONFIG_WRITE = "d7f010e1-660d-46e9-96c3-19c4148bdab5"
CONFIG_NOTIFY = "d7f010e2-660d-46e9-96c3-19c4148bdab5"
KRLY_SERVICE = "0000ff00-0000-1000-8000-00805f9b34fb"
KRLY_WRITE = "0000ff01-0000-1000-8000-00805f9b34fb"
KRLY_NOTIFY = "0000ff02-0000-1000-8000-00805f9b34fb"
# Servicio de actualización de firmware (OTA). Este programa NUNCA escribe en él.
OTA_SERVICE = "2de516f0-50f5-45d5-a1b2-c3565de543ae"


class Op(IntEnum):
    # Lecturas (consultas al mando)
    READ_NAME = 0x90
    READ_VID_PID_VERSION = 0x91
    HOST_GUID = 0x93
    READ_BUTTON_MODE = 0x97
    LOAD_BUTTON = 0x98
    READ_3D = 0x9A
    READ_PRESS_GUN = 0xA4
    READ_TURBO = 0xA5
    READ_SLIDE_SCREEN = 0xA6
    READ_MACRO = 0xA7
    TWO_IN_ONE_STATE = 0xA8
    HOST_MENU = 0xB0
    HOST_STICK = 0xB1
    HOST_TRIGGER = 0xB2
    HOST_MOTOR = 0xB3
    HOST_TURBO = 0xB4
    HOST_MACRO = 0xB5
    HOST_CHANGE_KEY = 0xB6
    HOST_LIGHTING = 0xB7
    # Escrituras de configuración
    WRITE_STICK = 0x31
    WRITE_TRIGGER = 0x32
    WRITE_MOTOR = 0x33
    WRITE_TURBO = 0x34
    WRITE_MACRO = 0x35
    WRITE_CHANGE_KEY = 0x36
    WRITE_LIGHTING = 0x37
    # Peligrosos: bloqueados siempre
    RECOVER = 0x16
    RESPONSE = 0x19
    SET_MODE = 0x1D       # cambia de "página"; una de ellas entra a bootloader / OTA
    NORMAL_MODE = 0x1E


# Lo único que se puede enviar. Todo lo demás se rechaza.
READ_OPS = frozenset(op for op in Op if 0x90 <= op <= 0xB7)
CONFIG_WRITE_OPS = frozenset({
    Op.WRITE_STICK, Op.WRITE_TRIGGER, Op.WRITE_MOTOR, Op.WRITE_TURBO,
    Op.WRITE_MACRO, Op.WRITE_CHANGE_KEY, Op.WRITE_LIGHTING,
})
BLOCKED_OPS = frozenset({Op.SET_MODE, Op.NORMAL_MODE, Op.RECOVER})


class ProtocolError(ValueError):
    pass


class UnsafeCommand(ProtocolError):
    """Comando que podría tocar firmware/bootloader o que no está verificado."""


def _build_crc_table() -> bytes:
    table = bytearray(256)
    for value in range(256):
        crc = value
        for _ in range(8):
            crc = (crc >> 1) ^ CRC_POLY if crc & 1 else crc >> 1
        table[value] = crc
    return bytes(table)


CRC_TABLE = _build_crc_table()


def crc8(data: bytes) -> int:
    crc = 0
    for b in data:
        crc = CRC_TABLE[crc ^ b]
    return crc


def _check_len(packet: bytes) -> None:
    if len(packet) < FRAME_OVERHEAD:
        raise ProtocolError(f"paquete muy corto ({len(packet)} bytes)")
    if len(packet) > MAX_PACKET:
        raise ProtocolError(f"paquete muy largo ({len(packet)} bytes, máx. {MAX_PACKET})")


def scramble(packet: bytes) -> bytes:
    _check_len(packet)
    n = len(packet)
    out = bytearray(n)
    b2, b3 = packet[2], packet[3]
    s = (b2 + b3) & 0xFF
    out[0] = packet[0] ^ ((s - 154) & 0xFF)
    out[1] = packet[1] ^ ((s + 155) & 0xFF)
    out[2] = ((b2 - 173) & 0xFF) ^ b3
    out[3] = ((b3 + 191) & 0xFF) ^ 219
    for i in range(4, n - 1):
        out[i] = packet[i] ^ ((s - SEND_DATA_KEY[i - 4]) & 0xFF)
    out[n - 1] = packet[n - 1]
    offset = (out[3] & 2) * 10
    for i in range(n):
        out[i] ^= SERIAL_KEY[offset + i]
    return bytes(out)


def unscramble(packet: bytes) -> bytes:
    _check_len(packet)
    n = len(packet)
    offset = 20 if (packet[3] ^ SERIAL_KEY[3]) & 2 else 0
    out = bytearray(b ^ SERIAL_KEY[offset + i] for i, b in enumerate(packet))
    b3 = ((out[3] ^ 219) - 191) & 0xFF
    out[3] = b3
    b2 = ((out[2] ^ b3) + 173) & 0xFF
    out[2] = b2
    s = (b2 + b3) & 0xFF
    out[1] ^= (s + 155) & 0xFF
    out[0] ^= (s - 154) & 0xFF
    for i in range(4, n - 1):
        out[i] ^= (s - SEND_DATA_KEY[i - 4]) & 0xFF
    return bytes(out)


@dataclass
class Packet:
    opcode: int
    length: int
    serial: int
    nonce: int
    payload: bytes
    crc: int

    @property
    def crc_valid(self) -> bool:
        body = bytes([self.opcode, self.length, self.serial, self.nonce]) + self.payload
        return crc8(body) == self.crc

    @property
    def op_name(self) -> str:
        try:
            return Op(self.opcode).name
        except ValueError:
            return f"0x{self.opcode:02X}"

    @classmethod
    def parse(cls, raw: bytes, scrambled: bool = True) -> "Packet":
        data = unscramble(raw) if scrambled else bytes(raw)
        _check_len(data)
        return cls(data[0], data[1], data[2], data[3], data[4:-1], data[-1])


def plain_length(payload_len: int) -> int:
    return 5 if payload_len == 0 else payload_len + FRAME_OVERHEAD


def build(opcode: int, payload: bytes, serial: int, nonce: int,
          length_field: int | None = None) -> bytes:
    """Arma y revuelve un paquete. Rechaza todo lo que no esté en la lista permitida."""
    check_safe(opcode)
    length = plain_length(len(payload)) if length_field is None else length_field
    body = bytes([opcode, length, serial & 0xFF, nonce & 0xFF]) + bytes(payload)
    return scramble(body + bytes([crc8(body)]))


def check_safe(opcode: int) -> None:
    if opcode in BLOCKED_OPS:
        raise UnsafeCommand(f"opcode 0x{opcode:02X} bloqueado (bootloader/firmware/reset)")
    if opcode not in READ_OPS and opcode not in CONFIG_WRITE_OPS:
        raise UnsafeCommand(f"opcode 0x{opcode:02X} desconocido: no se envía")


class SerialCounter:
    """Contador de serie: alterna el bit alto (1, 130, 3, 132, ...)."""

    def __init__(self) -> None:
        self.n = 0

    def next(self) -> int:
        self.n += 1
        low = self.n % 128
        return low + 128 if self.n % 2 == 0 else low


def response_data(payload: bytes) -> bytes:
    """Datos de una respuesta RESPONSE (0x19) a una lectura: [tamaño][datos...].

    El mando responde con opcode 0x19 y el mismo serial de la consulta. Para la
    mayoría de las lecturas antiguas (0x90, 0x91...) Keylinker toma el primer
    byte como tamaño; para las de RAW_REPLY_OPS (0xB0..0xB7 y otras) usa la carga
    entera, así que ahí hay que usar `Packet.payload` directamente.
    """
    if not payload:
        return b""
    return payload[1:1 + payload[0]]


def parse_version_reply(payload: bytes) -> dict:
    """Datos de READ_VID_PID_VERSION (0x91), como los interpreta Keylinker 3.66.

    Recibe los datos ya sin el byte de tamaño (ver `response_data`):
    [vid_hi, vid_lo, pid_hi, pid_lo, ver_mayor, ver_menor, banderas]
    banderas: 3 bits altos = generación de protocolo (2 = protocolo "Host",
    el que usa x20ctl), 1 bit = sensor, 4 bits bajos = modelo.
    Sin el 7.º byte, Keylinker usa el protocolo antiguo.
    """
    if len(payload) < 6:
        raise ProtocolError("respuesta de versión incompleta")
    info = {
        "vid": f"{payload[0]:02X}{payload[1]:02X}",
        "pid": f"{payload[2]:02X}{payload[3]:02X}",
        "firmware": f"{payload[4]:x}.{payload[5]:02x}",
    }
    if len(payload) == 7:
        flags = payload[6]
        gen, model = flags >> 5, flags & 0x0F
        info.update(generacion=gen, sensor=(flags >> 4) & 1, modelo=model)
        info["protocolo"] = "Host (nuevo, como x20ctl)" if gen == 2 else f"antiguo (generación {gen})"
    else:
        info["protocolo"] = "antiguo (sin byte de banderas)"
    return info


def _bits(value: int, names: list) -> list:
    """Nombres de los bits encendidos; names[0] es el bit 0."""
    return [n for i, n in enumerate(names) if n and value & (1 << i)]


def parse_menu_reply(payload: bytes) -> dict:
    """Respuesta a HOST_MENU tipo 1 (0xB0 [0, 1]), como la lee Keylinker 3.66.

    Para 0xB0 Keylinker NO quita el primer byte: usa la carga útil entera
    (HostActivity.initMenu). Índices 1..10:
      1 palancas (bit0 izq, bit1 der)      2 gatillos (bit0 izq, bit1 der)
      3 motores (bit0 izq, bit1 der, bit2 sup. der, bit3 inf. der)
      4 turbo                              5 macros (bit0..7 = M1..M5, M6, ML, MR)
      6 reasignar botones                  7 iluminación (bit0..3 = zona 1..4)
      8 ecualizador (bit1 = macros de formato nuevo, según ConnectionActivity)
      9 NFC (bit7 NFC, bit6 mando "Pro", bit5 izq, bit4 der, bits0..3 ranuras)
     10 sensor de movimiento
    """
    if len(payload) < 11:
        raise ProtocolError("respuesta de menú incompleta")
    p = payload
    return {
        "palancas": _bits(p[1], ["izquierda", "derecha"]),
        "gatillos": _bits(p[2], ["izquierdo", "derecho"]),
        "motores": _bits(p[3], ["izquierdo", "derecho", "superior derecho", "inferior derecho"]),
        "turbo": p[4] > 0,
        "macros": _bits(p[5], ["M1", "M2", "M3", "M4", "M5", "M6", "ML", "MR"]),
        "reasignar_botones": p[6] > 0,
        "iluminacion_zonas": _bits(p[7], ["1", "2", "3", "4"]),
        "ecualizador": p[8] > 0,
        "macros_formato_nuevo": bool(p[8] & 0x02),
        "nfc": {
            "byte": f"{p[9]:02X}",
            "pro": bool(p[9] & 0x40),
            "ranuras": _bits(p[9], ["1", "2", "3", "4"]),
        },
        "sensor_movimiento": p[10] > 0,
    }


# Opcodes cuya respuesta Keylinker guarda entera (sin quitar el primer byte),
# según ZXBTHelper.addCache en Keylinker 3.66.
RAW_REPLY_OPS = frozenset({
    0x98, 0x9A, 0xA5, 0xA4, 0xA6, 0xA7, 0xB3, 0xB4, 0x34, 0x33, 0xB5, 0x35,
    0x36, 0xB7, 0x37, 0xB1, 0x31, 0xB2, 0x32, 0x93, 0xB6, 0xA8, 0xB0,
})


def parse_lighting_reply(chunks: list, zonas: int = 1) -> dict:
    """Respuestas a HOST_LIGHTING (0xB7 [pos]) como las une Keylinker 3.66.

    `chunks` son las cargas útiles (payload completo) de las respuestas a
    pos 0, 1, ... en orden. El primer byte de la de pos 0 es el total de bytes
    de iluminación; Keylinker pide total // 15 páginas más. Cada zona usa 6
    bytes: R, G, B, d4, d5, brillo. Velocidad = (d5 & 0x0F) << 8 | d4;
    respiración = bit 7 de d5. (HostActivity.onDeviceLighting)
    """
    if not chunks or not chunks[0]:
        raise ProtocolError("sin datos de iluminación")
    total = chunks[0][0]
    datos = bytes(chunks[0][1:]) + b"".join(bytes(c) for c in chunks[1:])
    info = {"total": total, "recibidos": len(datos), "completo": len(datos) >= total,
            "paginas_necesarias": 1 + total // 15, "zonas": []}
    for z in range(min(total // 6, zonas)):
        b = datos[z * 6:z * 6 + 6]
        if len(b) < 6:
            break
        r, g, bl, d4, d5, brillo = b
        info["zonas"].append({
            "zona": z + 1, "color": f"#{r:02X}{g:02X}{bl:02X}",
            "brillo": brillo, "velocidad": ((d5 & 0x0F) << 8) | d4,
            "respiracion": bool(d5 & 0x80), "d4": d4, "d5": d5,
        })
    return info


def build_lighting_write(zonas: list, count_host: int = 7, count_save: int = 1,
                         nonce: int = 0x42) -> list:
    """Paquetes de WRITE_LIGHTING (0x37) como los arma Keylinker 3.66.

    Verificado en un G3 V2 real el 13/12/2026: el verde se aplicó y la relectura lo confirmó.

    `zonas`: lista de (R, G, B, d4, d5, brillo), una por zona que muestra el menú.
    Datos = [len(zonas)*6, ...zonas], partidos en páginas de 15 bytes
    (ZXBTHelper.writeLightingData). Por página (CodeHelper.writeHostLightingData):
      byte de largo = (count_host % 8) << 5 | (largo_datos + 5)   (count_host baja de 7 a 0)
      serial = (count_save % 2) << 7 | página << 3 | (count_save % 8)
    """
    datos = [len(zonas) * 6]
    for z in zonas:
        if len(z) != 6 or any(not 0 <= v <= 255 for v in z):
            raise ProtocolError("cada zona son 6 valores de 0 a 255")
        datos += list(z)
    paquetes = []
    for pagina in range(0, (len(datos) + 14) // 15):
        trozo = bytes(datos[pagina * 15:(pagina + 1) * 15])
        largo = ((count_host % 8) << 5) | (len(trozo) + 5)
        serial = ((count_save % 2) << 7) | ((pagina & 0x0F) << 3) | (count_save % 8)
        paquetes.append(build(Op.WRITE_LIGHTING, trozo, serial, nonce, length_field=largo))
        count_host = 7 if count_host == 0 else count_host - 1
        count_save += 1
    return paquetes
