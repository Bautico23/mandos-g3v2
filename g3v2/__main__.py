"""Línea de comandos.

    python -m g3v2 scan [--all]        busca mandos cercanos (no envía nada)
    python -m g3v2 gatt <MAC>          lista los servicios BLE del mando (no envía nada)
    python -m g3v2 info <MAC>          consultas de SOLO LECTURA: nombre y versión
    python -m g3v2 usb                 lista interfaces HID por USB/dongle (no envía nada)
    python -m g3v2 decode <hex>        decodifica un paquete capturado
    python -m g3v2 consultas           muestra en hex las consultas de lectura (para nRF Connect)

    python -m g3v2 estado <MAC>                    lee y muestra todos los ajustes
    python -m g3v2 respaldo <MAC> [archivo.json]   guarda todos los ajustes
    python -m g3v2 restaurar <MAC> archivo.json    vuelve a escribir un respaldo
    python -m g3v2 luz <MAC> [--color #RRGGBB] [--brillo 0-255] [--respiracion si|no]
    python -m g3v2 vibracion <MAC> [--izquierdo 0-100] [--derecho 0-100]
    python -m g3v2 palancas <MAC> [--lado izquierda|derecha|ambos] [--zona-muerta N]
                       [--rango-max N] [--invertir-x si|no] [--invertir-y si|no] [--intercambiar si|no]
    python -m g3v2 gatillos <MAC> [--lado ...] [--zona-muerta N] [--rango-max N] [--intercambiar si|no]
    python -m g3v2 turbo <MAC> [--manual A,B] [--auto X] [--velocidad N]
    python -m g3v2 botones <MAC> [A=B ...] [--reset]

Toda escritura guarda antes un respaldo en ~/mandos-g3v2-respaldos y después
vuelve a leer para confirmar. La luz está verificada en un G3 V2 real; lo demás
no se probó todavía en un mando real.
"""

from __future__ import annotations

import argparse
import asyncio
import json

from . import discovery
from .protocol import (Op, Packet, ProtocolError, build, parse_menu_reply, parse_version_reply,
                       response_data)


def main() -> None:
    ap = argparse.ArgumentParser(prog="g3v2", description="Herramienta para mandos Machenike G3 V2")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--all", action="store_true", help="mostrar todos los dispositivos BLE")
    s.add_argument("--timeout", type=float, default=8.0)
    g = sub.add_parser("gatt")
    g.add_argument("address")
    i = sub.add_parser("info")
    i.add_argument("address")
    sub.add_parser("usb")
    sub.add_parser("consultas")
    d = sub.add_parser("decode")
    d.add_argument("hex", nargs="+")
    d.add_argument("--plain", action="store_true", help="el paquete no está revuelto")
    _add_settings_commands(sub)
    args = ap.parse_args()

    if args.cmd in SETTINGS_CMDS:
        try:
            asyncio.run(_settings(args))
        except (ProtocolError, ConnectionError, TimeoutError) as e:
            raise SystemExit(f"Error: {e}")
        return

    if args.cmd == "scan":
        print(json.dumps(asyncio.run(discovery.scan(args.timeout, args.all)), indent=2, ensure_ascii=False))
    elif args.cmd == "gatt":
        print(json.dumps(asyncio.run(discovery.dump_gatt(args.address)), indent=2, ensure_ascii=False))
    elif args.cmd == "info":
        asyncio.run(_info(args.address))
    elif args.cmd == "usb":
        from .usb import list_hid
        print(json.dumps(list_hid(), indent=2, ensure_ascii=False))
    elif args.cmd == "consultas":
        print("READ_VID_PID_VERSION:", build(Op.READ_VID_PID_VERSION, b"", 1, 0).hex().upper())
        print("READ_NAME:           ", build(Op.READ_NAME, bytes([0]), 1, 0).hex().upper())
        print("HOST_MENU tipo 1:    ", build(Op.HOST_MENU, bytes([0, 1]), 1, 0x42).hex().upper())
        print("HOST_LIGHTING pág. 0:", build(Op.HOST_LIGHTING, bytes([0]), 1, 0x42).hex().upper())
        print("HOST_LIGHTING pág. 1:", build(Op.HOST_LIGHTING, bytes([1]), 1, 0x42).hex().upper())
    elif args.cmd == "decode":
        for h in args.hex:
            p = Packet.parse(bytes.fromhex(h.replace(":", "")), scrambled=not args.plain)
            print(f"{p.op_name:<22} len=0x{p.length:02X} serial={p.serial} nonce=0x{p.nonce:02X} "
                  f"payload={p.payload.hex(' ')} crc_ok={p.crc_valid}")
            if p.opcode == Op.RESPONSE and p.crc_valid:
                data = response_data(p.payload)
                print(f"    datos (serial {p.serial}): {data.hex(' ')}")
                if len(data) == 7:
                    print("    si es la respuesta a READ_VID_PID_VERSION:", parse_version_reply(data))
                if len(p.payload) == 11:
                    print("    si es la respuesta a HOST_MENU (tipo 1):")
                    print(json.dumps(parse_menu_reply(p.payload), indent=6, ensure_ascii=False))


async def _info(address: str) -> None:
    from .commands import Pad
    async with Pad.ble(address) as pad:
        for op, payload in ((Op.READ_NAME, b"\x00"), (Op.READ_VID_PID_VERSION, b"")):
            try:
                data = response_data(await pad.query(op, payload))
                print(f"{op.name}: {data.hex(' ')}")
                if op == Op.READ_VID_PID_VERSION and len(data) >= 6:
                    print("   ", parse_version_reply(data))
            except (TimeoutError, ProtocolError) as e:
                print(f"{op.name}: {e}")
        print("Menú:", json.dumps(pad.menu, ensure_ascii=False))


SETTINGS_CMDS = ("estado", "respaldo", "restaurar", "luz", "vibracion", "palancas",
                 "gatillos", "turbo", "botones")


def _yesno(v):
    if v is None:
        return None
    v = v.strip().lower()
    if v in ("si", "sí", "s", "1", "true", "on"):
        return True
    if v in ("no", "n", "0", "false", "off"):
        return False
    raise SystemExit(f"Valor sí/no inválido: {v}")


def _keys(text):
    from .settings import key_code
    if text is None:
        return None
    return [key_code(t) for t in text.split(",") if t.strip()]


def _add_settings_commands(sub) -> None:
    for name in SETTINGS_CMDS:
        p = sub.add_parser(name)
        p.add_argument("address", help="dirección del mando (ver `scan`)")
        if name == "respaldo":
            p.add_argument("archivo", nargs="?")
        elif name == "restaurar":
            p.add_argument("archivo")
            p.add_argument("--solo", help="ajustes separados por coma (p. ej. iluminacion,vibracion)")
        elif name == "luz":
            p.add_argument("--color")
            p.add_argument("--brillo", type=int)
            p.add_argument("--respiracion")
            p.add_argument("--zona", type=int, default=1)
        elif name == "vibracion":
            p.add_argument("--izquierdo", type=int)
            p.add_argument("--derecho", type=int)
        elif name in ("palancas", "gatillos"):
            p.add_argument("--lado", default="ambos", choices=["izquierda", "derecha", "ambos"])
            p.add_argument("--zona-muerta", type=int)
            p.add_argument("--rango-max", type=int)
            p.add_argument("--intercambiar")
            if name == "palancas":
                p.add_argument("--invertir-x")
                p.add_argument("--invertir-y")
        elif name == "turbo":
            p.add_argument("--manual", help="botones con turbo manual, p. ej. A,B (vacío = ninguno)")
            p.add_argument("--auto", help="botones con turbo automático")
            p.add_argument("--velocidad", type=int, help="intervalo en pasos de 10 ms")
        elif name == "botones":
            p.add_argument("cambios", nargs="*", help="BOTÓN=DESTINO, p. ej. A=B")
            p.add_argument("--reset", action="store_true", help="quitar todas las reasignaciones")


def _result(ok: bool, path) -> None:
    print("Listo: el mando confirmó el cambio." if ok else
          "Ojo: al volver a leer, el mando no muestra el cambio. Podés restaurar el respaldo.")
    if path:
        print(f"Respaldo previo: {path}")


async def _settings(a) -> None:
    from .commands import Pad, KINDS
    from .settings import key_code
    async with Pad.ble(a.address) as pad:
        if a.cmd == "estado":
            for k, obj in (await pad.read_all()).items():
                print(f"{k}: {json.dumps(await pad.describe(k, obj), ensure_ascii=False)}")
        elif a.cmd == "respaldo":
            print("Respaldo guardado en", await pad.backup(a.archivo))
        elif a.cmd == "restaurar":
            solo = set(a.solo.split(",")) if a.solo else None
            if solo and not solo <= set(KINDS):
                raise SystemExit(f"Ajustes válidos: {', '.join(KINDS)}")
            for k, ok in (await pad.restore(a.archivo, solo)).items():
                print(f"{k}: {'restaurado' if ok else 'escrito, pero la relectura no coincide'}")
            print(f"Respaldo previo: {pad.backup_path}")
        elif a.cmd == "luz":
            _result(await pad.set_lighting(a.color, a.brillo, _yesno(a.respiracion), a.zona - 1),
                    pad.backup_path)
        elif a.cmd == "vibracion":
            _result(await pad.set_vibration(a.izquierdo, a.derecho), pad.backup_path)
        elif a.cmd in ("palancas", "gatillos"):
            _result(await pad.set_axes(a.cmd, a.lado, a.zona_muerta, a.rango_max,
                                       _yesno(getattr(a, "invertir_x", None)),
                                       _yesno(getattr(a, "invertir_y", None)),
                                       _yesno(a.intercambiar)), pad.backup_path)
        elif a.cmd == "turbo":
            _result(await pad.set_turbo(_keys(a.manual), _keys(a.auto), a.velocidad), pad.backup_path)
        elif a.cmd == "botones":
            cambios = {}
            for c in a.cambios:
                o, _, d = c.partition("=")
                cambios[key_code(o)] = key_code(d)
            _result(await pad.remap(cambios, reset=a.reset), pad.backup_path)


if __name__ == "__main__":
    main()
