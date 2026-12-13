"""Diagnóstico de conexión: una sola corrida, todo queda en diagnostico.txt.

    python -m g3v2.diagnostico [archivo]

Solo hace LECTURAS: pide la versión (0x91) y el menú (0xB0). No cambia ningún
ajuste, no empareja el mando y nunca toca el servicio de firmware (OTA).
"""

from __future__ import annotations

import asyncio
import platform
import sys
import time
import traceback

from .discovery import looks_like_pad
from .protocol import (CONFIG_SERVICE, KRLY_SERVICE, OTA_SERVICE, Op, Packet, build,
                       parse_menu_reply, parse_version_reply, response_data)

QUERIES = [("versión", Op.READ_VID_PID_VERSION, b""), ("menú", Op.HOST_MENU, bytes([0, 1]))]


class Log:
    def __init__(self, path):
        self.f = open(path, "w", encoding="utf-8")
        self.t0 = time.monotonic()

    def __call__(self, msg=""):
        line = f"[{time.monotonic() - self.t0:6.2f}] {msg}"
        print(line)
        self.f.write(line + "\n")
        self.f.flush()


def decode(data: bytes) -> str:
    try:
        p = Packet.parse(data)
        out = f"op=0x{p.opcode:02X} serial={p.serial} carga={p.payload.hex(' ')} crc_ok={p.crc_valid}"
        if p.crc_valid and len(p.payload) == 11:
            out += f" | menú: {parse_menu_reply(p.payload)}"
        elif p.crc_valid:
            try:
                out += f" | versión: {parse_version_reply(response_data(p.payload))}"
            except Exception:
                pass
        return out
    except Exception as e:
        return f"no se pudo decodificar ({e})"


async def run(log: Log) -> None:
    log(f"Sistema: {platform.platform()} | Python {sys.version.split()[0]}")
    try:
        import bleak
    except Exception as e:
        log(f"FALTA bleak: {e}")
        return
    try:
        from importlib.metadata import version
        log(f"bleak {version('bleak')}")
    except Exception:
        log("bleak (versión desconocida)")

    log("Buscando dispositivos Bluetooth LE durante 10 s…")
    try:
        found = await bleak.BleakScanner.discover(timeout=10.0, return_adv=True)
    except Exception as e:
        log(f"ERROR al buscar (¿el adaptador está prendido?): {e!r}")
        return
    pads, others = [], 0
    for dev, adv in found.values():
        name = dev.name or adv.local_name or ""
        uuids = [str(u).lower() for u in (adv.service_uuids or [])]
        if looks_like_pad(name, uuids):
            pads.append((dev, adv))
            log(f"  MANDO? {dev.address} nombre={name!r} rssi={adv.rssi} servicios={uuids}")
        else:
            others += 1
    log(f"Otros dispositivos vistos: {others}")
    if not pads:
        log("No apareció ningún mando. Revisá que esté prendido en modo Bluetooth y no conectado a otro equipo.")
        return

    dev, _adv = sorted(pads, key=lambda p: -(p[1].rssi or -999))[0]
    log(f"Conectando a {dev.address}…")
    client = bleak.BleakClient(dev, timeout=20.0)
    try:
        await client.connect()
        log(f"Conectado: {client.is_connected} | MTU: {getattr(client, 'mtu_size', '?')}")
        config = None
        for svc in client.services:
            tag = " (OTA: no se toca)" if svc.uuid.lower() == OTA_SERVICE else ""
            log(f"  servicio {svc.uuid}{tag}")
            for ch in svc.characteristics:
                log(f"    característica {ch.uuid} {sorted(ch.properties)}")
            if svc.uuid.lower() in (CONFIG_SERVICE, KRLY_SERVICE) and config is None:
                config = svc
        if config is None:
            log("No está el servicio de configuración KeyLinker.")
            return

        notified: asyncio.Queue = asyncio.Queue()
        write_char = None
        for ch in config.characteristics:
            props = set(ch.properties)
            if props & {"notify", "indicate"}:
                try:
                    await client.start_notify(ch, lambda c, d, u=ch.uuid: notified.put_nowait((u, bytes(d))))
                    log(f"Notificaciones activadas en {ch.uuid}")
                except Exception as e:
                    log(f"ERROR activando notificaciones en {ch.uuid}: {e!r}")
            if props & {"write", "write-without-response"} and write_char is None:
                write_char = ch
        if write_char is None:
            log("No hay característica de escritura en el servicio de configuración.")
            return
        await asyncio.sleep(1.0)

        serial = 1
        for nombre, op, payload in QUERIES:
            for with_resp in (True, False):
                raw = build(op, payload, serial, 0x42)
                serial += 1
                while not notified.empty():
                    notified.get_nowait()
                modo = "con respuesta" if with_resp else "sin respuesta"
                log(f"Pido {nombre} ({modo}) en {write_char.uuid}: {raw.hex().upper()}")
                try:
                    await client.write_gatt_char(write_char, raw, response=with_resp)
                except Exception as e:
                    log(f"  ERROR al escribir: {e!r}")
                    continue
                end = time.monotonic() + 5.0
                got = False
                while time.monotonic() < end:
                    try:
                        uuid, data = await asyncio.wait_for(notified.get(), timeout=end - time.monotonic())
                    except asyncio.TimeoutError:
                        break
                    got = True
                    log(f"  RESPUESTA en {uuid}: {data.hex().upper()}")
                    log(f"    {decode(data)}")
                if not got:
                    log("  sin respuesta en 5 s")
        for ch in config.characteristics:
            if "read" in ch.properties:
                try:
                    log(f"Lectura directa de {ch.uuid}: {bytes(await client.read_gatt_char(ch)).hex()}")
                except Exception as e:
                    log(f"Lectura directa de {ch.uuid} falló: {e!r}")
    except Exception:
        log("ERROR:\n" + traceback.format_exc())
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass
        log("Fin del diagnóstico.")


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else "diagnostico.txt"
    log = Log(path)
    try:
        asyncio.run(run(log))
    except Exception:
        log("ERROR:\n" + traceback.format_exc())
    print(f"\nListo. Mandá el archivo {path}.")


if __name__ == "__main__":
    main()
