"""Conexión con el mando y operaciones de alto nivel (leer, respaldar, escribir).

Reglas que no se cambian:
- Nunca se envía nada al servicio OTA ni opcodes de bootloader/firmware
  (0x1D SET_MODE, 0x1E, 0x16 RECOVER). `protocol.build` los rechaza y
  `BleLink.send` vuelve a comprobar la característica.
- Antes de la primera escritura de cada conexión se guarda un respaldo completo
  de los ajustes en un archivo JSON.
- Solo se escribe lo que el menú del mando dice que tiene.
- Después de cada escritura se vuelve a leer para confirmar que quedó.

Estado: la iluminación está verificada en un G3 V2 real. Las demás escrituras
usan el mismo armado de paquetes pero no se probaron en un mando real.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from . import settings as S
from .protocol import (CONFIG_NOTIFY, CONFIG_SERVICE, CONFIG_WRITE, KRLY_NOTIFY,
                       KRLY_SERVICE, KRLY_WRITE, OTA_SERVICE, Op, Packet, ProtocolError,
                       READ_OPS, SerialCounter, UnsafeCommand, build,
                       parse_menu_reply, parse_version_reply, response_data)

KINDS = ("palancas", "gatillos", "vibracion", "turbo", "botones", "iluminacion")
VERIFIED = {"iluminacion"}
BACKUP_DIR = Path.home() / "mandos-g3v2-respaldos"


class Link:
    """Transporte: manda un paquete ya armado y devuelve la respuesta cruda.

    Está separado de `Pad` para poder probar todo con un mando simulado.
    """

    async def send(self, raw: bytes, expect_reply: bool = True) -> bytes | None:
        raise NotImplementedError


class BleLink(Link):
    """Conexión Bluetooth LE con bleak.

    Escribe con respuesta ("write request"), como nRF Connect: es el único modo
    que el G3 V2 acepta (verificado desde Windows 11 el 13/12/2026). Solo si la
    característica ofrece los dos modos y la primera consulta no tiene
    respuesta, prueba una vez con el otro y se queda con el que funcione.
    """

    REPLY_TIMEOUT = 5.0

    def __init__(self, address: str, log=None):
        self.address = address
        self.client = None
        self.write_uuid = None
        self.notify_uuid = None
        self.with_response = True
        self._mode_known = False
        self.log = log or (lambda msg: None)
        self.replies: asyncio.Queue[bytes] = asyncio.Queue()

    async def open(self) -> None:
        import bleak
        dev = await bleak.BleakScanner.find_device_by_address(self.address, timeout=20.0)
        if dev is None:
            raise ConnectionError("No encontré el mando. Despertalo y cerrá Keylinker en el teléfono.")
        self.client = bleak.BleakClient(dev, timeout=20.0)
        await self.client.connect()
        self.log(f"conectado a {self.address}")
        uuids = {s.uuid.lower() for s in self.client.services}
        if CONFIG_SERVICE in uuids:
            self.write_uuid, self.notify_uuid = CONFIG_WRITE, CONFIG_NOTIFY
        elif KRLY_SERVICE in uuids:
            self.write_uuid, self.notify_uuid = KRLY_WRITE, KRLY_NOTIFY
        else:
            await self.client.disconnect()
            raise ConnectionError("Este mando no tiene el servicio de configuración de KeyLinker.")
        char = self.client.services.get_characteristic(self.write_uuid)
        props = set(char.properties) if char else set()
        # El G3 V2 solo acepta "write" (con respuesta): así respondió en una PC con Windows 11
        # (diagnóstico del 13/12/2026); las escrituras sin respuesta se pierden sin error.
        self.with_response = "write" in props or "write-without-response" not in props
        self._mode_known = not ({"write", "write-without-response"} <= props)
        self.log(f"escritura {self.write_uuid} {sorted(props)}; con respuesta={self.with_response}")
        await self.client.start_notify(self.notify_uuid, self._on_notify)
        await asyncio.sleep(0.5)  # Windows tarda un poco en activar las notificaciones

    def _on_notify(self, _c, data) -> None:
        self.log(f"notificación: {bytes(data).hex()}")
        self.replies.put_nowait(bytes(data))

    async def close(self) -> None:
        if self.client and self.client.is_connected:
            await self.client.disconnect()

    async def _write(self, raw: bytes, with_response: bool) -> None:
        char = self.client.services.get_characteristic(self.write_uuid)
        if char is None or char.service_uuid.lower() == OTA_SERVICE:
            raise UnsafeCommand("característica de escritura inválida")
        while not self.replies.empty():
            self.replies.get_nowait()
        self.log(f"envío ({'con' if with_response else 'sin'} respuesta): {raw.hex()}")
        await self.client.write_gatt_char(char, raw, response=with_response)

    async def _wait(self, timeout: float) -> bytes | None:
        try:
            return await asyncio.wait_for(self.replies.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None

    async def send(self, raw: bytes, expect_reply: bool = True) -> bytes | None:
        await self._write(raw, self.with_response)
        if not expect_reply:
            return await self._wait(0.6)
        reply = await self._wait(self.REPLY_TIMEOUT)
        if reply is None and not self._mode_known:
            self.log("sin respuesta; pruebo el otro modo de escritura")
            await self._write(raw, not self.with_response)
            reply = await self._wait(self.REPLY_TIMEOUT)
            if reply is not None:
                self.with_response = not self.with_response
        if reply is None:
            raise TimeoutError("El mando no respondió. Ejecutá diagnostico.bat y mandame el archivo "
                               "diagnostico.txt que se abre.")
        self._mode_known = True
        return reply


class Pad:
    """Mando conectado: lecturas, respaldo y escrituras con verificación."""

    def __init__(self, link: Link, backup_dir: Path | None = None):
        self.link = link
        self.serial = SerialCounter()
        self.counters = S.WriteCounters()
        self.version: dict | None = None
        self.menu: dict | None = None
        self.menu_raw: bytes | None = None
        self.backup_dir = Path(backup_dir) if backup_dir else BACKUP_DIR
        self.backup_path: Path | None = None
        self._turbo_lists: tuple[list[int], list[int]] | None = None

    @classmethod
    def ble(cls, address: str, **kw) -> "Pad":
        return cls(BleLink(address), **kw)

    async def __aenter__(self):
        if hasattr(self.link, "open"):
            await self.link.open()
        # Igual que Keylinker y que la prueba con nRF Connect: primero la versión, después el menú.
        self.version = await self.read_version()
        await self.read_menu()
        return self

    async def __aexit__(self, *exc):
        if hasattr(self.link, "close"):
            await self.link.close()

    # ---------------- lecturas ----------------
    async def query(self, op: int, payload: bytes = b"\x00") -> bytes:
        """Lectura (0x90-0xB7). Devuelve la carga completa de la respuesta."""
        if op not in READ_OPS:
            raise UnsafeCommand(f"0x{op:02X} no es una lectura")
        raw = build(op, payload, self.serial.next(), os.urandom(1)[0])
        reply = Packet.parse(await self.link.send(raw))
        if not reply.crc_valid:
            raise ProtocolError("respuesta con CRC inválido")
        return reply.payload

    async def query_pages(self, op: int, extra: bytes = b"") -> list[bytes]:
        """Lectura paginada como Keylinker: página 0 y luego total//15 páginas más."""
        first = await self.query(op, bytes([0]) + extra)
        pages = [first]
        for p in range(1, S.pages_needed(first)):
            pages.append(await self.query(op, bytes([p]) + extra))
        return pages

    async def read_version(self) -> dict:
        return parse_version_reply(response_data(await self.query(Op.READ_VID_PID_VERSION, b"")))

    async def read_menu(self) -> dict:
        self.menu_raw = await self.query(Op.HOST_MENU, bytes([0, 1]))
        self.menu = parse_menu_reply(self.menu_raw)
        return self.menu

    def has(self, kind: str) -> bool:
        m = self.menu or {}
        key = {"palancas": "palancas", "gatillos": "gatillos", "vibracion": "motores",
               "turbo": "turbo", "botones": "reasignar_botones",
               "iluminacion": "iluminacion_zonas"}.get(kind)
        return bool(key and m.get(key))

    def _need(self, kind: str) -> None:
        if not self.has(kind):
            raise ProtocolError(f"el menú del mando no incluye «{kind}»")

    async def read_sticks(self) -> S.Axes:
        return S.Axes.parse(await self.query(Op.HOST_STICK), S.STICK_SCALE)

    async def read_triggers(self) -> S.Axes:
        return S.Axes.parse(await self.query(Op.HOST_TRIGGER), S.TRIGGER_SCALE)

    async def read_motors(self) -> S.Motors:
        return S.Motors.parse(await self.query(Op.HOST_MOTOR))

    async def turbo_lists(self) -> tuple[list[int], list[int]]:
        """(botones con turbo manual, botones con turbo automático)."""
        if self._turbo_lists is None:
            self._turbo_lists = S.parse_turbo_support(await self.query_pages(Op.HOST_MENU, bytes([4])))
        return self._turbo_lists

    async def read_turbo(self) -> S.Turbo:
        return S.Turbo.parse(await self.query(Op.HOST_TURBO))

    async def read_remap(self) -> S.Remap:
        support = await self.query_pages(Op.HOST_MENU, bytes([3]))
        current = await self.query_pages(Op.HOST_CHANGE_KEY)
        return S.Remap.parse(support, current)

    async def read_lighting(self) -> S.Lighting:
        zonas = len(self.menu.get("iluminacion_zonas") or []) or 1
        return S.Lighting.parse(await self.query_pages(Op.HOST_LIGHTING), zonas)

    async def read(self, kind: str):
        return await {"palancas": self.read_sticks, "gatillos": self.read_triggers,
                      "vibracion": self.read_motors, "turbo": self.read_turbo,
                      "botones": self.read_remap, "iluminacion": self.read_lighting}[kind]()

    async def read_all(self) -> dict:
        """Lee todo lo que el menú reporta."""
        out: dict = {}
        for k in KINDS:
            if self.has(k):
                out[k] = await self.read(k)
        return out

    async def describe(self, kind: str, obj) -> dict:
        if kind == "turbo":
            return obj.as_dict((await self.turbo_lists())[0])
        return obj.as_dict()

    # ---------------- respaldo ----------------
    async def backup(self, path: Path | None = None) -> Path:
        """Guarda en JSON todo lo que el mando reporta (legible y en bytes para restaurar)."""
        estado = await self.read_all()
        data = {"creado": time.strftime("%Y-%m-%d %H:%M:%S"), "menu": self.menu,
                "menu_crudo": self.menu_raw.hex(), "ajustes": {}}
        for k, obj in estado.items():
            data["ajustes"][k] = {"legible": await self.describe(k, obj),
                                  "escribir_hex": encode(k, obj).hex()}
        if path is None:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            path = self.backup_dir / time.strftime("respaldo-%Y%m%d-%H%M%S.json")
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        self.backup_path = Path(path)
        return self.backup_path

    async def restore(self, path: Path, solo: set[str] | None = None) -> dict[str, bool]:
        """Vuelve a escribir los ajustes de un respaldo. Devuelve {ajuste: quedó_bien}."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        menu_crudo = data.get("menu_crudo")
        if menu_crudo and bytes.fromhex(menu_crudo)[:11] != self.menu_raw[:11]:
            raise ProtocolError("ese respaldo es de un mando con otro menú; no lo restauro")
        hechos = {}
        for k, entry in data.get("ajustes", {}).items():
            if solo and k not in solo:
                continue
            datos = bytes.fromhex(entry["escribir_hex"])
            await self._write(k, datos)
            hechos[k] = await self._verify(k, datos)
        return hechos

    # ---------------- escrituras ----------------
    _OPS = {"palancas": Op.WRITE_STICK, "gatillos": Op.WRITE_TRIGGER, "vibracion": Op.WRITE_MOTOR,
            "turbo": Op.WRITE_TURBO, "botones": Op.WRITE_CHANGE_KEY, "iluminacion": Op.WRITE_LIGHTING}

    async def _write(self, kind: str, datos: bytes) -> None:
        self._need(kind)
        if self.backup_path is None:
            await self.backup()
        single = kind in ("palancas", "gatillos", "vibracion", "turbo")
        for raw in S.build_host_write(self._OPS[kind], datos, self.counters,
                                      os.urandom(1)[0], single_page=single):
            await self.link.send(raw, expect_reply=False)
            await asyncio.sleep(0.05)

    async def _verify(self, kind: str, expected: bytes) -> bool:
        await asyncio.sleep(0.2)
        return encode(kind, await self.read(kind)) == expected

    async def apply(self, kind: str, obj) -> bool:
        """Escribe un ajuste y lo vuelve a leer. True si quedó igual a lo pedido."""
        datos = encode(kind, obj)
        await self._write(kind, datos)
        return await self._verify(kind, datos)

    async def set_lighting(self, color: str | None = None, brillo: int | None = None,
                           respiracion: bool | None = None, zona: int = 0) -> bool:
        luz = await self.read_lighting()
        if not 0 <= zona < len(luz.zonas):
            raise ProtocolError(f"el mando tiene {len(luz.zonas)} zona(s) de luz")
        z = luz.zonas[zona]
        if color is not None:
            z.r, z.g, z.b = S.parse_color(color)
        if brillo is not None:
            if not 0 <= brillo <= 255:
                raise ProtocolError("brillo de 0 a 255")
            z.brillo = brillo
        if respiracion is not None:
            z.d5 = (z.d5 | 0x80) if respiracion else (z.d5 & 0x7F)
        return await self.apply("iluminacion", luz)

    async def set_vibration(self, izquierdo: int | None = None, derecho: int | None = None) -> bool:
        return await self.apply("vibracion", (await self.read_motors()).with_pct(izquierdo, derecho))

    async def remap(self, cambios: dict[int, int] | None = None, reset: bool = False) -> bool:
        rm = await self.read_remap()
        if reset:
            rm.reset()
        for o, d in (cambios or {}).items():
            rm.set(o, d)
        return await self.apply("botones", rm)

    async def set_axes(self, kind: str, lado: str = "ambos", zona_muerta: int | None = None,
                       rango_max: int | None = None, invertir_x: bool | None = None,
                       invertir_y: bool | None = None, intercambiar: bool | None = None) -> bool:
        if kind not in ("palancas", "gatillos"):
            raise ProtocolError("kind debe ser palancas o gatillos")
        ax = await self.read(kind)
        sides = [ax.izquierda, ax.derecha] if lado == "ambos" else [getattr(ax, lado)]
        for s in sides:
            if zona_muerta is not None:
                s.zona_muerta = zona_muerta
            if rango_max is not None:
                s.rango_max = rango_max
            if kind == "palancas" and invertir_x is not None:
                s.flags = (s.flags | 1) if invertir_x else (s.flags & ~1)
            if kind == "palancas" and invertir_y is not None:
                s.flags = (s.flags | 2) if invertir_y else (s.flags & ~2)
        if intercambiar is not None:
            for s in (ax.izquierda, ax.derecha):
                s.flags = (s.flags | 4) if intercambiar else (s.flags & ~4)
        return await self.apply(kind, ax)

    async def set_turbo(self, manual: list[int] | None = None, auto: list[int] | None = None,
                        velocidad: int | None = None) -> bool:
        """manual/auto: listas completas de botones con turbo (None = no cambiar)."""
        lista, lista_auto = await self.turbo_lists()
        actual = await self.read_turbo()

        def mask(codes, permitidos):
            m = 0
            for c in codes:
                if c not in permitidos or c not in lista:
                    raise ProtocolError(f"{S.key_name(c)} no admite ese turbo en este mando")
                m |= 1 << lista.index(c)
            return m
        m = actual.manual if manual is None else mask(manual, lista)
        a = actual.auto if auto is None else mask(auto, lista_auto)
        m &= ~a  # un botón es manual o automático, no las dos cosas
        return await self.apply("turbo", actual.with_bits(m, a, velocidad))


def encode(kind: str, obj) -> bytes:
    """Bytes que se escriben para un ajuste (mismo formato que su lectura)."""
    if kind in ("palancas", "gatillos", "botones", "iluminacion"):
        return obj.encode()
    return obj.raw
