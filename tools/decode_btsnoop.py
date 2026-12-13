"""Extrae y decodifica el tráfico KeyLinker de un archivo btsnoop_hci.log.

Uso:
    python tools/decode_btsnoop.py btsnoop_hci.log [--handles 0x0010,0x0012]

Muestra cada escritura del teléfono al mando (TX) y cada notificación del mando
(RX) en el canal ATT, con la hora, el handle y el paquete decodificado cuando
tiene el formato KeyLinker (CRC válido). Solo lee el archivo.
"""

from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import struct
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from g3v2.protocol import MAX_PACKET, Packet, ProtocolError  # noqa: E402

BTSNOOP_EPOCH_DELTA_US = 0x00DCDDB30F2F8000  # de 0000-01-01 a 1970-01-01, en µs
ATT_CID = 0x0004
ATT_OPS = {0x12: "write_req", 0x52: "write_cmd", 0x1B: "notify", 0x1D: "indicate"}


def records(path: pathlib.Path):
    data = path.read_bytes()
    if data[:8] != b"btsnoop\x00":
        raise SystemExit("No es un archivo btsnoop (¿lo sacaste del bugreport?)")
    _ver, link = struct.unpack(">II", data[8:16])
    pos = 16
    while pos + 24 <= len(data):
        _orig, incl, flags, _drops, ts = struct.unpack(">IIIIq", data[pos:pos + 24])
        pkt = data[pos + 24:pos + 24 + incl]
        pos += 24 + incl
        if link == 1002:            # H4: primer byte = tipo de paquete
            if not pkt or pkt[0] != 0x02:
                continue
            pkt = pkt[1:]
        elif link != 1001:          # 1001 = solo HCI sin tipo, con bit de dirección
            continue
        sent = (flags & 1) == 0     # bit 0: 0 = enviado por el teléfono
        yield ts, sent, pkt


def att_values(path: pathlib.Path):
    for ts, sent, acl in records(path):
        if len(acl) < 8:
            continue
        pb = (struct.unpack("<H", acl[0:2])[0] >> 12) & 0x3
        if pb == 0x1:               # fragmento de continuación: se ignora
            continue
        l2_len, cid = struct.unpack("<HH", acl[4:8])
        if cid != ATT_CID:
            continue
        att = acl[8:8 + l2_len]
        if len(att) < 3 or att[0] not in ATT_OPS:
            continue
        handle = struct.unpack("<H", att[1:3])[0]
        yield ts, sent, ATT_OPS[att[0]], handle, att[3:]


def fmt_time(ts: int) -> str:
    try:
        t = dt.datetime(1970, 1, 1) + dt.timedelta(microseconds=ts - BTSNOOP_EPOCH_DELTA_US)
        return t.strftime("%H:%M:%S.%f")[:-3] + " UTC"
    except (OverflowError, ValueError):
        return str(ts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("log", type=pathlib.Path)
    ap.add_argument("--handles", help="filtrar por handles ATT, ej. 0x0010,0x0012")
    args = ap.parse_args()
    wanted = {int(h, 0) for h in args.handles.split(",")} if args.handles else None
    for ts, sent, kind, handle, value in att_values(args.log):
        if wanted and handle not in wanted:
            continue
        line = f"{fmt_time(ts)} {'TX' if sent else 'RX'} {kind:<9} h=0x{handle:04X} {value.hex(' ')}"
        if 5 <= len(value) <= MAX_PACKET:
            try:
                p = Packet.parse(value)
                if p.crc_valid:
                    line += f"\n    -> {p.op_name} serial={p.serial} payload={p.payload.hex(' ')}"
            except ProtocolError:
                pass
        print(line)


if __name__ == "__main__":
    main()
