import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from g3v2.protocol import (CRC_TABLE, Op, Packet, SerialCounter, UnsafeCommand, build, crc8,
                           parse_version_reply, response_data)


class ProtocolTests(unittest.TestCase):
    def test_crc_table_matches_reference(self):
        for idx, expected in [(0, 0), (1, 121), (2, 242), (3, 139), (15, 222),
                              (32, 79), (64, 158), (128, 235), (200, 19), (255, 40)]:
            self.assertEqual(CRC_TABLE[idx], expected)
        self.assertEqual(crc8(bytes([0xB0, 0x07, 0x01, 0x42, 0x00, 0x01])), 0x99)

    def test_golden_packets(self):
        # Mismos bytes que las pruebas del proyecto x20ctl.
        self.assertEqual(build(Op.HOST_MENU, bytes([0, 1]), 1, 0x42),
                         bytes([0x50, 0xB9, 0xCE, 0x79, 0xCA, 0xCB, 0xCA]))
        self.assertEqual(build(Op.HOST_MENU, bytes([0, 1]), 1, 0x03),
                         bytes([0x7B, 0xCA, 0x82, 0xBA, 0x24, 0x29, 0x76]))

    def test_round_trip(self):
        for nonce in (0, 1, 2, 0x42, 0x7F, 0xFE, 0xFF):
            p = Packet.parse(build(Op.HOST_MENU, bytes([0, 1]), 1, nonce))
            self.assertEqual((p.opcode, p.length, p.serial, p.nonce), (0xB0, 7, 1, nonce))
            self.assertEqual(p.payload, bytes([0, 1]))
            self.assertTrue(p.crc_valid)

    def test_firmware_ops_are_blocked(self):
        for op in (0x1D, 0x1E, 0x16, 0x99):
            with self.assertRaises(UnsafeCommand):
                build(op, b"\x00", 1, 0)

    def test_version_reply(self):
        info = parse_version_reply(bytes([0x04, 0x5E, 0x02, 0x8E, 0x01, 0x44, 0x47]))
        self.assertEqual(info["generacion"], 2)
        self.assertEqual(info["modelo"], 7)
        self.assertIn("antiguo", parse_version_reply(bytes(6))["protocolo"])

    def test_real_g3v2_reply(self):
        # Respuesta real de un Machenike G3 V2 a 57CB81C75E (2026-12-13).
        p = Packet.parse(bytes.fromhex("D0D895A03A8D280CCD5F28FE47"))
        self.assertTrue(p.crc_valid)
        self.assertEqual(p.opcode, Op.RESPONSE)
        self.assertEqual(p.serial, 1)
        info = parse_version_reply(response_data(p.payload))
        self.assertEqual((info["vid"], info["pid"], info["firmware"]), ("1006", "2011", "1.48"))
        self.assertEqual((info["generacion"], info["modelo"]), (2, 1))

    def test_serial_counter(self):
        sc = SerialCounter()
        self.assertEqual([sc.next() for _ in range(4)], [1, 130, 3, 132])


class TestMenuG3V2(unittest.TestCase):
    def test_real_g3v2_menu(self):
        from g3v2.protocol import parse_menu_reply
        p = Packet.parse(bytes.fromhex("2F8EB19701446134CEC8C4856FE49736"))
        self.assertTrue(p.crc_valid)
        self.assertEqual(p.opcode, Op.RESPONSE)
        self.assertEqual(p.payload.hex(), "0a03030301030301 02c000".replace(" ", ""))
        m = parse_menu_reply(p.payload)
        self.assertEqual(m["palancas"], ["izquierda", "derecha"])
        self.assertEqual(m["gatillos"], ["izquierdo", "derecho"])
        self.assertEqual(m["motores"], ["izquierdo", "derecho"])
        self.assertTrue(m["turbo"])
        self.assertEqual(m["macros"], ["M1", "M2"])
        self.assertTrue(m["reasignar_botones"])
        self.assertEqual(m["iluminacion_zonas"], ["1"])
        self.assertTrue(m["nfc"]["pro"])
        self.assertEqual(m["nfc"]["ranuras"], [])
        self.assertFalse(m["sensor_movimiento"])

    def test_lighting_query(self):
        self.assertEqual(build(Op.HOST_LIGHTING, bytes([0]), 1, 0x42).hex().upper(), "57B8CE79CAAA")


class TestLightingG3V2(unittest.TestCase):
    def test_real_lighting_page0(self):
        from g3v2.protocol import parse_lighting_reply
        p = Packet.parse(bytes.fromhex("F8A9CD78CD0AF644A4064797C9F6C88B6ACF33A2"))
        self.assertTrue(p.crc_valid)
        self.assertEqual(p.opcode, Op.RESPONSE)
        info = parse_lighting_reply([p.payload], zonas=1)
        self.assertEqual(info["total"], 24)
        self.assertFalse(info["completo"])
        self.assertEqual(info["paginas_necesarias"], 2)
        z = info["zonas"][0]
        self.assertEqual((z["color"], z["brillo"], z["velocidad"], z["respiracion"]),
                         ("#FF0000", 255, 0, False))

    def test_lighting_page1_query(self):
        self.assertEqual(build(Op.HOST_LIGHTING, bytes([1]), 1, 0x42).hex().upper(), "57B8CE79CBD3")


class TestLightingWrite(unittest.TestCase):
    def test_g3v2_lighting_packets(self):
        from g3v2.protocol import build_lighting_write
        verde = build_lighting_write([(0, 255, 0, 0, 0, 255)], count_host=7, count_save=1, nonce=0x42)
        rojo = build_lighting_write([(255, 0, 0, 0, 0, 255)], count_host=6, count_save=2, nonce=0x43)
        self.assertEqual([p.hex().upper() for p in verde], ["57D24E794C4A8AC72589C66E"])
        self.assertEqual([p.hex().upper() for p in rojo], ["3D7EC37AE1945E43A3F7142F"])
        p = Packet.parse(verde[0])
        self.assertTrue(p.crc_valid)
        self.assertEqual((p.opcode, p.length, p.serial), (0x37, 0xEC, 0x81))


if __name__ == "__main__":
    unittest.main()
