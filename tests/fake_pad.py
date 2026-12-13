"""Mando simulado para las pruebas: responde como un G3 V2.

Menú, versión e iluminación son los datos reales leídos de un G3 V2 real
el 13/12/2026. Palancas, gatillos, vibración, turbo y botones son valores
inventados con el formato que espera Keylinker (no hay lecturas reales de esos).
"""

from g3v2.protocol import (BLOCKED_OPS, MAX_PACKET, Op, Packet, crc8, plain_length,
                           scramble)

REAL_VERSION_RAW = bytes.fromhex("D0D895A03A8D280CCD5F28FE47")
REAL_MENU = bytes.fromhex("0a03030301030301 02c000".replace(" ", ""))
REAL_LIGHTING = bytes.fromhex("18ff00000000ff00ff00108040 0000ff408080808080a080ff".replace(" ", ""))


def reply(serial: int, payload: bytes) -> bytes:
    body = bytes([Op.RESPONSE, plain_length(len(payload)), serial, 0x11]) + payload
    return scramble(body + bytes([crc8(body)]))


class FakeLink:
    def __init__(self):
        self.sent: list[Packet] = []
        self.state = {
            Op.HOST_STICK: bytes([14, 5, 0, 30, 30, 70, 70, 0, 5, 0, 30, 30, 70, 70, 0]),
            Op.HOST_TRIGGER: bytes([14, 10, 0, 60, 60, 140, 140, 0, 10, 0, 60, 60, 140, 140, 0]),
            Op.HOST_MOTOR: bytes([8, 0x80, 0x80, 0, 0, 1, 2, 3, 4]),
            Op.HOST_TURBO: bytes([13, 4, 0, 0, 0, 0, 0, 0, 0, 0, 7, 9, 7, 9]),
            Op.HOST_CHANGE_KEY: bytes([0]),
            Op.HOST_LIGHTING: REAL_LIGHTING,
        }
        # HOST_MENU tipo 3 (botones reasignables) y tipo 4 (turbo)
        self.menu_lists = {
            3: bytes([5, 8, 1, 0x86, 20, 0x82]),          # A B X Y LB RB L4 R4
            4: bytes([8, 6, 1, 0x84, 5, 6, 4, 1, 0x84]),  # manual A..RB, auto A..Y
        }
        self._pending: dict[int, dict[int, bytes]] = {}

    @staticmethod
    def _page(full: bytes, page: int) -> bytes:
        return full[page * 15:(page + 1) * 15]

    async def send(self, raw: bytes, expect_reply: bool = True):
        assert len(raw) <= MAX_PACKET
        pkt = Packet.parse(raw)
        assert pkt.crc_valid
        assert pkt.opcode not in BLOCKED_OPS
        self.sent.append(pkt)
        op, p = pkt.opcode, pkt.payload
        if op == Op.READ_VID_PID_VERSION:
            return REAL_VERSION_RAW
        if op == Op.HOST_MENU:
            data = REAL_MENU if p[1] == 1 else self._page(self.menu_lists[p[1]], p[0])
            return reply(pkt.serial, data)
        if op in self.state:
            return reply(pkt.serial, self._page(self.state[op], p[0]))
        if 0x31 <= op <= 0x37:
            read_op = op + 0x80
            page = (pkt.serial >> 3) & 0x0F
            assert pkt.length & 0x1F == len(p) + 5
            pages = self._pending.setdefault(read_op, {})
            pages[page] = p
            full = b"".join(pages[i] for i in sorted(pages))
            if len(full) >= (full[0] + 1 if read_op != Op.HOST_STICK and read_op != Op.HOST_TRIGGER
                             and read_op != Op.HOST_MOTOR and read_op != Op.HOST_TURBO else 1):
                self.state[read_op] = full
                self._pending.pop(read_op)
            return None
        raise AssertionError(f"opcode inesperado 0x{op:02X}")

    def writes(self):
        return [p for p in self.sent if 0x31 <= p.opcode <= 0x37]
