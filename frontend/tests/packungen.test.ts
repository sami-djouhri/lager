/**
 * Packungszaehlung der Web-Inventur, dieselben Faelle wie PackungenTest.kt in
 * der Lager-App: beide Seiten muessen gleich zaehlen.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { eingabe, je, soll, verteile, type PackPosten } from '../src/packungen';

const p = (id: number, menge: number, o: Partial<PackPosten> = {}): PackPosten =>
  ({ id, menge, einheit: 'g', packung: 500, mhd: null, ...o });
const obj = (m: Map<number, number>) => Object.fromEntries(m);

test('alle Packungen gescannt heisst genau Soll', () => {
  assert.deepEqual(obj(verteile([p(1, 1000)], 2)), { 1: 1000 });
});

test('angebrochene Packung zaehlt als vorhanden', () => {
  const hafer = p(1, 850);
  assert.equal(soll(hafer), 2);
  assert.deepEqual(obj(verteile([hafer], 2)), { 1: 850 });
  assert.deepEqual(obj(verteile([hafer], 1)), { 1: 500 });
});

test('fehlende und zusaetzliche Packungen in ganzen Packungen', () => {
  assert.deepEqual(obj(verteile([p(1, 1000)], 0)), { 1: 0 });
  assert.deepEqual(obj(verteile([p(1, 1000)], 3)), { 1: 1500 });
});

test('zwei Posten: erst die fruehere Frist', () => {
  const alt = p(1, 500, { mhd: '2026-12-01' });
  const neu = p(2, 1000, { mhd: '2027-03-01' });
  assert.deepEqual(obj(verteile([neu, alt], 1)), { 1: 500, 2: 0 });
  assert.deepEqual(obj(verteile([neu, alt], 2)), { 1: 500, 2: 500 });
  assert.deepEqual(obj(verteile([neu, alt], 3)), { 1: 500, 2: 1000 });
  assert.deepEqual(obj(verteile([neu, alt], 4)), { 1: 500, 2: 1500 });
});

test('Posten ohne Frist kommt nach dem mit Frist', () => {
  const ohne = p(1, 500);
  const mit = p(2, 500, { mhd: '2027-01-01' });
  assert.deepEqual(obj(verteile([ohne, mit], 1)), { 2: 500, 1: 0 });
});

test('Stueck braucht keine Packungsgroesse', () => {
  const eier = p(1, 6, { einheit: 'piece', packung: null });
  assert.equal(je(eier), 1);
  assert.deepEqual(obj(verteile([eier], 5)), { 1: 5 });
});

test('ohne Packungsgroesse wird eingetippt', () => {
  const mehl = p(1, 1000, { packung: null });
  assert.equal(je(mehl), null);
  assert.equal(verteile([mehl], 3).size, 0);
});

test('Eingabe rundet nicht', () => {
  assert.equal(eingabe(350.25), '350,25');
  assert.equal(eingabe(1000), '1000');
});
