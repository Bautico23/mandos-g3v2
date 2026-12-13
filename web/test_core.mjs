// Pruebas del núcleo de la página (node web/test_core.mjs). Mismos vectores que tests/ de Python.
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const html = readFileSync(new URL('./index.html', import.meta.url), 'utf8');
const code = html.match(/<script id="g3core">([\s\S]*?)<\/script>/)[1];
const G3 = new Function(code + ';return G3;')();
const H = (a) => G3.toHex(a).toUpperCase();
let n = 0; const t = (name, fn) => Promise.resolve().then(fn).then(() => { n++; console.log('ok', name); });

await t('vectores de escritura de luz', () => {
  const c = new G3.WriteCounters();
  assert.equal(H(G3.buildHostWrite(0x37, [6, 0, 255, 0, 0, 0, 255], c, 0x42)[0]), '57D24E794C4A8AC72589C66E');
  assert.equal(H(G3.buildHostWrite(0x37, [6, 255, 0, 0, 0, 0, 255], c, 0x43)[0]), '3D7EC37AE1945E43A3F7142F');
});
await t('consultas verificadas', () => {
  assert.equal(H(G3.build(0x91, [], 1, 0)), '57CB81C75E');
  assert.equal(H(G3.build(0xB0, [0, 1], 1, 0x42)), '50B9CE79CACBCA');
  assert.equal(H(G3.build(0xB7, [1], 1, 0x42)), '57B8CE79CBD3');
});
await t('respuesta real de versión', () => {
  const p = G3.parse(G3.fromHex('D0D895A03A8D280CCD5F28FE47'));
  assert.ok(p.crcOk);
  const v = G3.parseVersion(G3.responseData(p.payload));
  assert.equal(v.firmware, '1.48'); assert.equal(v.generacion, 2);
});
await t('firmware bloqueado', () => {
  for (const op of [0x16, 0x1D, 0x1E, 0x35, 0x00, 0xFF]) assert.throws(() => G3.build(op, [0], 1, 1));
  assert.throws(() => G3.buildHostWrite(0x1D, [0], new G3.WriteCounters(), 1));
});
await t('ida y vuelta del revuelto', () => {
  for (let i = 0; i < 500; i++) {
    const len = 5 + (i % 16), p = Array.from({ length: len }, (_, j) => (i * 31 + j * 7) & 255);
    assert.deepEqual(G3.unscramble(G3.scramble(p)), p);
  }
});
await t('servicios pedidos: solo configuración', () => {
  for (const all of [true, false]) {
    const o = JSON.stringify(G3.requestOptions(all)).toLowerCase();
    assert.ok(!o.includes('2de516f0') && !o.includes('ff12'));
  }
});

// Mando simulado (igual que tests/fake_pad.py)
const RESP = (serial, payload) => { const body = [0x19, payload.length ? payload.length + 5 : 5, serial, 0x11, ...payload]; body.push(G3.crc8(body)); return G3.scramble(body); };
class FakeLink {
  constructor() {
    this.sent = []; this.pending = {};
    this.state = { 0xB1: [14, 5, 0, 30, 30, 70, 70, 0, 5, 0, 30, 30, 70, 70, 0], 0xB2: [14, 10, 0, 60, 60, 140, 140, 0, 10, 0, 60, 60, 140, 140, 0],
      0xB3: [8, 0x80, 0x80, 0, 0, 1, 2, 3, 4], 0xB4: [13, 4, 0, 0, 0, 0, 0, 0, 0, 0, 7, 9, 7, 9], 0xB6: [0],
      0xB7: G3.fromHex('18ff00000000ff00ff001080400000ff408080808080a080ff') };
    this.lists = { 3: [5, 8, 1, 0x86, 20, 0x82], 4: [8, 6, 1, 0x84, 5, 6, 4, 1, 0x84] };
  }
  async send(raw) {
    assert.ok(raw.length <= 20); const p = G3.parse(raw); assert.ok(p.crcOk); this.sent.push({ raw, p });
    const op = p.opcode, pl = p.payload, page = (a, i) => a.slice(i * 15, i * 15 + 15);
    if (op === 0x91) return G3.fromHex('D0D895A03A8D280CCD5F28FE47');
    if (op === 0xB0) return RESP(p.serial, pl[1] === 1 ? G3.fromHex('0a0303030103030102c000') : page(this.lists[pl[1]], pl[0]));
    if (this.state[op]) return RESP(p.serial, page(this.state[op], pl[0]));
    if (op >= 0x31 && op <= 0x37) {
      const r = op + 0x80, pg = (p.serial >> 3) & 15; assert.equal(p.length & 31, pl.length + 5);
      const pend = (this.pending[r] ||= {}); pend[pg] = pl;
      const full = [].concat(...Object.keys(pend).sort((a, b) => a - b).map((k) => pend[k]));
      const need = [0xB1, 0xB2, 0xB3, 0xB4].includes(r) ? 1 : full[0] + 1;
      if (full.length >= need) { this.state[r] = full; delete this.pending[r]; }
      return null;
    }
    throw new Error('opcode inesperado ' + op);
  }
}
const nonceFijo = () => 0x42;
async function escenario() {
  const link = new FakeLink(); let resp = null;
  const pad = new G3.Pad(link, { nonce: nonceFijo, onBackup: (d) => { resp = d; } });
  await pad.open();
  const out = {};
  let l = await pad.read('iluminacion'); l.zonas[0].r = 0; l.zonas[0].g = 255; out.luz = (await pad.apply('iluminacion', l)).ok;
  out.vib = (await pad.apply('vibracion', G3.motorsWith(await pad.read('vibracion'), 30, 70))).ok;
  let a = await pad.read('palancas'); a.izquierda.zona_muerta = 10; a.derecha.flags |= 1; out.pal = (await pad.apply('palancas', a)).ok;
  let g = await pad.read('gatillos'); g.izquierda.rango_max = 180; out.gat = (await pad.apply('gatillos', g)).ok;
  const [lista] = await pad.turboLists(); const tb = await pad.read('turbo');
  out.turbo = (await pad.apply('turbo', G3.turboWith(tb, 1 << lista.indexOf(1), 1 << lista.indexOf(2), 6))).ok;
  let r = await pad.read('botones'); r.actual[r.origen.indexOf(1)] = 2; out.bot = (await pad.apply('botones', r)).ok;
  r = await pad.read('botones'); out.botLeido = r.actual.slice();
  out.restore = await pad.restore(resp);
  out.backup = resp.ajustes;
  out.writes = link.sent.filter((s) => s.p.opcode >= 0x31 && s.p.opcode <= 0x37).map((s) => H(s.raw));
  return out;
}
await t('mando simulado: todos los ajustes y el respaldo', async () => {
  const o = await escenario();
  for (const k of ['luz', 'vib', 'pal', 'gat', 'turbo', 'bot']) assert.ok(o[k], k);
  assert.deepEqual(o.botLeido, [2, 2, 3, 4, 5, 6, 20, 21]);
  assert.ok(Object.values(o.restore).every(Boolean));
  console.log(JSON.stringify({ writes: o.writes, backup: Object.fromEntries(Object.entries(o.backup).map(([k, v]) => [k, v.escribir_hex])) }));
});
console.log(n + ' pruebas pasan');
