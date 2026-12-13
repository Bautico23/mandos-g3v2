"""Pruebas de la app contra el mando simulado (tests/fake_pad.py)."""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_pad import FakeLink, REAL_LIGHTING  # noqa: E402
from g3v2 import settings as S  # noqa: E402
from g3v2.commands import Pad  # noqa: E402
from g3v2.protocol import Op, ProtocolError  # noqa: E402


def run(coro):
    return asyncio.run(coro)


class AppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.link = FakeLink()
        self.pad = Pad(self.link, backup_dir=Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    async def _open(self):
        await self.pad.__aenter__()
        return self.pad

    def test_host_write_matches_verified_vector(self):
        c = S.WriteCounters()
        green = S.build_host_write(Op.WRITE_LIGHTING, bytes([6, 0, 255, 0, 0, 0, 255]), c, 0x42)
        self.assertEqual(green[0].hex().upper(), "57D24E794C4A8AC72589C66E")
        red = S.build_host_write(Op.WRITE_LIGHTING, bytes([6, 255, 0, 0, 0, 0, 255]), c, 0x43)
        self.assertEqual(red[0].hex().upper(), "3D7EC37AE1945E43A3F7142F")

    def test_read_all_and_backup(self):
        async def go():
            pad = await self._open()
            self.assertTrue(all(pad.has(k) for k in ("palancas", "gatillos", "vibracion",
                                                      "turbo", "botones", "iluminacion")))
            luz = await pad.read_lighting()
            self.assertEqual(len(luz.zonas), 1)
            self.assertEqual(luz.zonas[0].color, "#FF0000")
            path = await pad.backup()
            return json.loads(path.read_text(encoding="utf-8"))
        data = run(go())
        self.assertEqual(set(data["ajustes"]), {"palancas", "gatillos", "vibracion", "turbo",
                                                "botones", "iluminacion"})
        self.assertEqual(data["ajustes"]["vibracion"]["legible"]["izquierdo_pct"], 50)
        self.assertEqual(data["ajustes"]["botones"]["escribir_hex"], "00")
        self.assertEqual(data["ajustes"]["turbo"]["legible"]["manual"], [])

    def test_lighting_write_backs_up_first_and_verifies(self):
        async def go():
            pad = await self._open()
            ok = await pad.set_lighting(color="#00FF00")
            return pad, ok
        pad, ok = run(go())
        self.assertTrue(ok)
        self.assertIsNotNone(pad.backup_path)
        self.assertEqual(self.link.state[Op.HOST_LIGHTING], bytes([6, 0, 255, 0, 0, 0, 255]))
        w = self.link.writes()[0]
        self.assertEqual((w.length, w.serial), (0xEC, 0x81))

    def test_vibration(self):
        ok = run(self._go(lambda p: p.set_vibration(izquierdo=100, derecho=0)))
        self.assertTrue(ok)
        self.assertEqual(self.link.state[Op.HOST_MOTOR], bytes([8, 255, 0, 0, 0, 1, 2, 3, 4]))

    def test_sticks_and_triggers(self):
        self.assertTrue(run(self._go(lambda p: p.set_axes("palancas", "izquierda", zona_muerta=10,
                                                          invertir_y=True))))
        st = self.link.state[Op.HOST_STICK]
        self.assertEqual((st[1], st[7], st[8]), (10, 2, 5))
        self.assertTrue(run(self._go(lambda p: p.set_axes("gatillos", rango_max=180,
                                                          intercambiar=True))))
        tr = self.link.state[Op.HOST_TRIGGER]
        self.assertEqual((tr[2], tr[7], tr[9], tr[14]), (20, 4, 20, 4))

    def test_axes_rejects_bad_range(self):
        with self.assertRaises(ProtocolError):
            run(self._go(lambda p: p.set_axes("palancas", zona_muerta=90, rango_max=50)))

    def test_remap_and_reset(self):
        async def go():
            pad = await self._open()
            ok1 = await pad.remap({S.key_code("A"): S.key_code("B")})
            after = await pad.read_remap()
            ok2 = await pad.remap(reset=True)
            return ok1, after, ok2
        ok1, after, ok2 = run(go())
        self.assertTrue(ok1 and ok2)
        self.assertEqual(after.as_dict()["A"], "B")
        self.assertEqual(self.link.state[Op.HOST_CHANGE_KEY], b"\x00")
        first = [w for w in self.link.writes() if w.opcode == Op.WRITE_CHANGE_KEY][0]
        self.assertEqual(first.payload, bytes([8, 2, 0, 0, 0, 0, 0, 0, 0]))

    def test_remap_rejects_unknown_button(self):
        with self.assertRaises(ProtocolError):
            run(self._go(lambda p: p.remap({S.key_code("Home"): S.key_code("A")})))

    def test_turbo(self):
        async def go():
            pad = await self._open()
            manual, auto = await pad.turbo_lists()
            ok = await pad.set_turbo(manual=[1, 2], auto=[3], velocidad=5)
            return manual, auto, ok, await pad.describe("turbo", await pad.read_turbo())
        manual, auto, ok, d = run(go())
        self.assertEqual(manual, [1, 2, 3, 4, 5, 6])
        self.assertEqual(auto, [1, 2, 3, 4])
        self.assertTrue(ok)
        self.assertEqual(d["manual"], ["A", "B"])
        self.assertEqual(d["automatico"], ["X"])
        t = self.link.state[Op.HOST_TURBO]
        self.assertEqual((t[1], t[4], t[7], t[12], t[13]), (5, 0b11, 0b100, 7, 9))

    def test_restore_returns_everything(self):
        async def go():
            pad = await self._open()
            path = await pad.backup()
            await pad.set_lighting(color="#0000FF")
            await pad.set_vibration(izquierdo=0)
            return await pad.restore(path)
        res = run(go())
        self.assertTrue(all(res.values()))
        self.assertEqual(self.link.state[Op.HOST_LIGHTING][1:7], REAL_LIGHTING[1:7])
        self.assertEqual(self.link.state[Op.HOST_MOTOR][1], 0x80)

    def test_never_sends_blocked_or_ota(self):
        run(self._go(lambda p: p.set_lighting(brillo=128)))
        self.assertTrue(all(0x31 <= pk.opcode <= 0x37 or 0x90 <= pk.opcode <= 0xB7
                            for pk in self.link.sent))

    def _go(self, fn):
        async def go():
            pad = await self._open()
            return await fn(pad)
        return go()


if __name__ == "__main__":
    unittest.main()
