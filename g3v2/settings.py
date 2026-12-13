"""Ajustes del protocolo "Host" de Keylinker: cómo se leen y cómo se escriben.

Todo sale del análisis estático de Keylinker 3.66 (HostActivity, ZXBTHelper,
CodeHelper) y del trabajo previo de x20ctl. Estado en el G3 V2 real:

- VERIFICADO: iluminación (lectura y escritura, 13/12/2026).
- SIN PROBAR en un mando real: palancas, gatillos, vibración, turbo y
  reasignación de botones. Siguen exactamente el mismo armado de paquetes que
  la iluminación, pero cada uno tiene su propio formato de datos.
- NO IMPLEMENTADO: macros (Keylinker usa otro armado de paquetes) y ecualizador.

Regla de seguridad para palancas, gatillos, vibración y turbo: el mando
devuelve los datos en el mismo formato en que se escriben, así que cada
escritura parte de lo que se acaba de leer y solo cambia los campos pedidos.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .protocol import Op, ProtocolError, build

# --------------------------------------------------------------------------
# Nombres de botones (ButtonUtil.BUTTON_CODE + nombres de los íconos)
# --------------------------------------------------------------------------
KEY_NAMES = {
    0x01: "A", 0x02: "B", 0x03: "X", 0x04: "Y", 0x05: "LB", 0x06: "RB",
    0x07: "LT", 0x08: "RT", 0x09: "Select", 0x0A: "Start", 0x0B: "L3", 0x0C: "R3",
    0x0D: "Abajo", 0x0E: "Arriba", 0x0F: "Derecha", 0x10: "Izquierda", 0x11: "Home",
    0x12: "L3D", 0x13: "R3D", 0x14: "L4", 0x15: "R4", 0x16: "L5", 0x17: "R5",
    0x18: "ML", 0x19: "MR", 0x1A: "MC", 0x1B: "M",
}
for _i in range(12):
    KEY_NAMES[0x1C + _i] = f"F{_i + 1}"
for _i, _c in enumerate("1234567890qwertyuiopasdfghjklzxcvbnm"):
    KEY_NAMES[0x28 + _i] = f"Tecla {_c.upper()}"
KEY_NAMES.update({
    0x4C: "Esc", 0x4D: "Tab", 0x4E: "Bloq Mayús", 0x4F: "Shift izq.", 0x50: "Ctrl izq.",
    0x51: "Alt izq.", 0x52: "Espacio", 0x53: "Alt der.", 0x54: "Ctrl der.",
    0x55: "Shift der.", 0x56: "Enter", 0x57: "Flecha arriba", 0x58: "Flecha abajo",
    0x59: "Flecha izq.", 0x5A: "Flecha der.", 0x5B: "Enter (der.)",
})
KEY_CODES = {v.lower(): k for k, v in KEY_NAMES.items()}


def key_name(code: int) -> str:
    return KEY_NAMES.get(code, f"0x{code:02X}")


def key_code(name: str) -> int:
    n = name.strip().lower()
    if n in KEY_CODES:
        return KEY_CODES[n]
    if n.startswith("0x"):
        return int(n, 16)
    raise ProtocolError(f"botón desconocido: {name}")


# --------------------------------------------------------------------------
# Armado de escrituras (igual para 0x31, 0x32, 0x33, 0x34, 0x36 y 0x37)
# --------------------------------------------------------------------------
WRITE_OF_READ = {
    Op.HOST_STICK: Op.WRITE_STICK, Op.HOST_TRIGGER: Op.WRITE_TRIGGER,
    Op.HOST_MOTOR: Op.WRITE_MOTOR, Op.HOST_TURBO: Op.WRITE_TURBO,
    Op.HOST_CHANGE_KEY: Op.WRITE_CHANGE_KEY, Op.HOST_LIGHTING: Op.WRITE_LIGHTING,
}


class WriteCounters:
    """Contadores que Keylinker mete en cada escritura (largo y serial).

    countHost baja de 7 a 0 y vuelve a 7; countSaveButtons sube desde 1.
    En el G3 V2 real se aceptaron 7/1 y luego 6/2.
    """

    def __init__(self) -> None:
        self.host = 0
        self.save = 0

    def next(self) -> tuple[int, int]:
        self.host = 7 if self.host == 0 else self.host - 1
        self.save += 1
        return self.host, self.save


def build_host_write(op: int, datos: bytes, counters: WriteCounters, nonce: int,
                     single_page: bool = False) -> list[bytes]:
    """Parte `datos` en páginas de 15 bytes y arma cada paquete como CodeHelper.writeHost*Data."""
    if op not in WRITE_OF_READ.values():
        raise ProtocolError(f"0x{op:02X} no es una escritura de ajustes soportada")
    datos = bytes(datos)
    if single_page and len(datos) > 15:
        raise ProtocolError("estos datos van en un solo paquete de hasta 15 bytes")
    paquetes = []
    paginas = max(1, (len(datos) + 14) // 15)
    for pagina in range(paginas):
        trozo = datos[pagina * 15:(pagina + 1) * 15] or b"\x00"
        host, save = counters.next()
        largo = ((host % 8) << 5) | (len(trozo) + 5)
        serial = ((save % 2) << 7) | ((pagina & 0x0F) << 3) | (save % 8)
        paquetes.append(build(op, trozo, serial, nonce, length_field=largo))
    return paquetes


# --------------------------------------------------------------------------
# Palancas (0xB1 / 0x31) y gatillos (0xB2 / 0x32): 15 bytes
#   [14, L.min, L.max_inv, L.x2, L.y2, L.x3, L.y3, L.flags, R.min, ... R.flags]
#   palancas: escala 0..100, flags bit2 = intercambiar, bit1 = invertir Y, bit0 = invertir X
#   gatillos: escala 0..200, flags bit2 = intercambiar
# --------------------------------------------------------------------------
@dataclass
class Side:
    zona_muerta: int        # min
    rango_max: int          # escala - max_inv
    curva: tuple            # (x2, y2, x3, y3)
    flags: int

    def as_dict(self) -> dict:
        return {"zona_muerta": self.zona_muerta, "rango_max": self.rango_max,
                "curva": list(self.curva), "flags": self.flags,
                "invertir_x": bool(self.flags & 1), "invertir_y": bool(self.flags & 2)}


@dataclass
class Axes:
    escala: int
    raw: bytes
    izquierda: Side
    derecha: Side

    @property
    def intercambiar(self) -> bool:
        return bool(self.izquierda.flags & 4)

    @classmethod
    def parse(cls, payload: bytes, escala: int) -> "Axes":
        if len(payload) < 15:
            raise ProtocolError("respuesta de palancas/gatillos incompleta")
        p = bytes(payload[:15])

        def side(o):
            return Side(p[o], escala - p[o + 1], (p[o + 2], p[o + 3], p[o + 4], p[o + 5]), p[o + 6])
        return cls(escala, p, side(1), side(8))

    def encode(self) -> bytes:
        out = bytearray(self.raw)
        out[0] = 14
        for o, s in ((1, self.izquierda), (8, self.derecha)):
            if not 0 <= s.zona_muerta < s.rango_max <= self.escala:
                raise ProtocolError(f"rango inválido: zona muerta {s.zona_muerta}, máximo {s.rango_max}")
            out[o] = s.zona_muerta
            out[o + 1] = self.escala - s.rango_max
            out[o + 2:o + 6] = bytes(s.curva)
            out[o + 6] = s.flags & 0xFF
        return bytes(out)

    def as_dict(self) -> dict:
        lados = {"izquierda": self.izquierda.as_dict(), "derecha": self.derecha.as_dict()}
        if self.escala == TRIGGER_SCALE:
            for d in lados.values():
                d.pop("invertir_x"), d.pop("invertir_y")
        return {**lados, "intercambiar": self.intercambiar}


STICK_SCALE = 100
TRIGGER_SCALE = 200


# --------------------------------------------------------------------------
# Vibración (0xB3 / 0x33): [8, m1, m2, m3, m4, apagado5..8]
#   porcentaje = ceil(byte / 256 * 100); byte = int(porcentaje * 256 / 100)
#   En el G3 V2: m1 = motor izquierdo, m2 = motor derecho.
#   Los bytes 5..8 (apagado automático) se reescriben tal como se leyeron.
# --------------------------------------------------------------------------
def motor_pct(b: int) -> int:
    return -(-b * 100 // 256)


def motor_byte(pct: int) -> int:
    if not 0 <= pct <= 100:
        raise ProtocolError("la vibración va de 0 a 100 %")
    return min(255, pct * 256 // 100)


@dataclass
class Motors:
    raw: bytes

    @classmethod
    def parse(cls, payload: bytes) -> "Motors":
        if len(payload) < 9:
            raise ProtocolError("respuesta de vibración incompleta")
        return cls(bytes(payload[:9]))

    @property
    def porcentajes(self) -> list[int]:
        return [motor_pct(b) for b in self.raw[1:5]]

    def with_pct(self, izquierdo: int | None = None, derecho: int | None = None) -> "Motors":
        out = bytearray(self.raw)
        out[0] = 8
        if izquierdo is not None:
            out[1] = motor_byte(izquierdo)
        if derecho is not None:
            out[2] = motor_byte(derecho)
        return Motors(bytes(out))

    def as_dict(self) -> dict:
        p = self.porcentajes
        return {"izquierdo_pct": p[0], "derecho_pct": p[1], "raw": self.raw.hex(" ")}


# --------------------------------------------------------------------------
# Listas comprimidas de botones (HOST_MENU tipo 3 y 4): un byte >= 0x80 (o > 128
# en turbo) significa "agregar (n & 0x7F) - 1 códigos seguidos al último".
# --------------------------------------------------------------------------
def expand_codes(data: bytes, turbo: bool = False) -> list[int]:
    out: list[int] = []
    for b in data:
        run = (b > 128) if turbo else bool(b & 0x80)
        if run and out:
            n = (b - 128) if turbo else (b & 0x7F)
            for _ in range(n - 1):
                out.append(out[-1] + 1)
        else:
            out.append(b)
    return out


def parse_turbo_support(pages: list[bytes]) -> tuple[list[int], list[int]]:
    """HOST_MENU [pág, 4] (HostActivity.onDeviceTooble).

    [total, cant_manual, códigos manuales..., cant_auto, códigos auto...]
    Devuelve (botones con turbo manual, botones con turbo automático). Los bits de
    turbo (manual y automático) se cuentan sobre la lista manual.
    """
    total, data = join_pages(pages)
    data = data[:total]
    if not data:
        return [], []
    cant = data[0]
    manual: list[int] = []
    auto: list[int] = []
    i = 1
    while i < len(data) and len(manual) < cant:
        b = data[i]
        if b > 128 and manual:
            manual.extend(range(manual[-1] + 1, manual[-1] + b - 128))
        else:
            manual.append(b)
        i += 1
    i += 1  # Keylinker salta el byte con la cantidad de automáticos
    for b in data[i:]:
        if b > 128 and auto:
            auto.extend(range(auto[-1] + 1, auto[-1] + b - 128))
        else:
            auto.append(b)
    return manual, auto


def join_pages(chunks: list[bytes]) -> tuple[int, bytes]:
    """Une respuestas paginadas: el primer byte de la primera es el total."""
    if not chunks or not chunks[0]:
        raise ProtocolError("sin datos")
    total = chunks[0][0]
    return total, bytes(chunks[0][1:]) + b"".join(bytes(c) for c in chunks[1:])


def pages_needed(first_payload: bytes) -> int:
    return 1 + (first_payload[0] // 15 if first_payload else 0)


# --------------------------------------------------------------------------
# Reasignación de botones
#   Botones que se pueden reasignar: HOST_MENU [pág, 3] → [total, cantidad, códigos comprimidos]
#   Asignación actual: 0xB6 [pág] → [total, código por botón] (0 = sin cambio);
#     una respuesta [0] sola = nada reasignado.
#   Escritura 0x36: [n, por botón: código nuevo si cambia, si no 0]; sin cambios = [0].
# --------------------------------------------------------------------------
@dataclass
class Remap:
    origen: list[int]
    actual: list[int] = field(default_factory=list)

    @classmethod
    def parse(cls, support_pages: list[bytes], current_pages: list[bytes]) -> "Remap":
        total, data = join_pages(support_pages)
        if not data:
            raise ProtocolError("lista de botones vacía")
        origen = expand_codes(data[1:total])
        if len(current_pages) == 1 and len(current_pages[0]) == 1 and current_pages[0][0] == 0:
            actual = list(origen)
        else:
            t, cur = join_pages(current_pages)
            cur = cur[:t]
            actual = [c if c else o for o, c in zip(origen, cur)]
            actual += origen[len(actual):]
        return cls(origen, actual)

    def encode(self) -> bytes:
        if len(self.actual) != len(self.origen):
            raise ProtocolError("la asignación no coincide con la lista de botones")
        if all(a == o for a, o in zip(self.actual, self.origen)):
            return b"\x00"
        if len(self.origen) > 255:
            raise ProtocolError("demasiados botones")
        return bytes([len(self.origen)] + [a if a != o else 0 for a, o in zip(self.actual, self.origen)])

    def set(self, boton: int, destino: int) -> None:
        if boton not in self.origen:
            raise ProtocolError(f"{key_name(boton)} no se puede reasignar en este mando")
        if destino not in self.origen:
            raise ProtocolError(f"{key_name(destino)} no es un destino que este mando ofrezca")
        self.actual[self.origen.index(boton)] = destino

    def reset(self) -> None:
        self.actual = list(self.origen)

    def as_dict(self) -> dict:
        return {key_name(o): key_name(a) for o, a in zip(self.origen, self.actual)}


# --------------------------------------------------------------------------
# Turbo (0xB4 [0] / 0x34): 14 bytes
#   [len, velocidad(x10 ms), d2, d3, manual(24 bits en d4..d6), auto(24 bits en d7..d9),
#    d10, d11, d12=d10, d13=d11]. El bit i corresponde al botón i de la lista de
#   HOST_MENU [pág, 4] (botones con turbo). Se reescribe partiendo de lo leído.
# --------------------------------------------------------------------------
@dataclass
class Turbo:
    raw: bytes

    @classmethod
    def parse(cls, payload: bytes) -> "Turbo":
        if len(payload) < 14:
            raise ProtocolError("respuesta de turbo incompleta")
        return cls(bytes(payload[:14]))

    def _bits(self, start: int) -> int:
        return self.raw[start] | self.raw[start + 1] << 8 | self.raw[start + 2] << 16

    @property
    def manual(self) -> int:
        return self._bits(4)

    @property
    def auto(self) -> int:
        return self._bits(7)

    def with_bits(self, manual: int | None = None, auto: int | None = None,
                  velocidad: int | None = None) -> "Turbo":
        out = bytearray(self.raw)
        for start, val in ((4, manual), (7, auto)):
            if val is not None:
                out[start:start + 3] = (val & 0xFFFFFF).to_bytes(3, "little")
        if velocidad is not None:
            if not 1 <= velocidad <= 255:
                raise ProtocolError("velocidad de turbo fuera de rango")
            out[1] = velocidad
        out[12], out[13] = out[10], out[11]
        return Turbo(bytes(out))

    def as_dict(self, botones: list[int] | None = None) -> dict:
        d = {"velocidad_x10ms": self.raw[1], "raw": self.raw.hex(" ")}
        if botones:
            d["manual"] = [key_name(c) for i, c in enumerate(botones) if self.manual >> i & 1]
            d["automatico"] = [key_name(c) for i, c in enumerate(botones) if self.auto >> i & 1]
        return d


# --------------------------------------------------------------------------
# Iluminación (0xB7 / 0x37) — VERIFICADO en el G3 V2
# --------------------------------------------------------------------------
@dataclass
class Zone:
    r: int
    g: int
    b: int
    d4: int = 0
    d5: int = 0
    brillo: int = 255

    @property
    def color(self) -> str:
        return f"#{self.r:02X}{self.g:02X}{self.b:02X}"

    @property
    def respiracion(self) -> bool:
        return bool(self.d5 & 0x80)

    @property
    def velocidad(self) -> int:
        return ((self.d5 & 0x0F) << 8) | self.d4

    def as_bytes(self) -> bytes:
        return bytes([self.r, self.g, self.b, self.d4, self.d5, self.brillo])

    def as_dict(self) -> dict:
        return {"color": self.color, "brillo": self.brillo,
                "respiracion": self.respiracion, "velocidad": self.velocidad}


def parse_color(text: str) -> tuple[int, int, int]:
    t = text.strip().lstrip("#")
    if len(t) != 6:
        raise ProtocolError("color en formato #RRGGBB")
    return int(t[0:2], 16), int(t[2:4], 16), int(t[4:6], 16)


@dataclass
class Lighting:
    zonas: list[Zone]

    @classmethod
    def parse(cls, pages: list[bytes], zonas_menu: int) -> "Lighting":
        total, data = join_pages(pages)
        zs = []
        for z in range(min(total // 6, zonas_menu)):
            b = data[z * 6:z * 6 + 6]
            if len(b) == 6:
                zs.append(Zone(*b))
        return cls(zs)

    def encode(self) -> bytes:
        return bytes([len(self.zonas) * 6]) + b"".join(z.as_bytes() for z in self.zonas)

    def as_dict(self) -> dict:
        return {"zonas": [z.as_dict() for z in self.zonas]}
