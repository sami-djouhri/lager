/** Dieselben Festwerte wie kategorie.test.ts in saganta/packages/ui. */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { kategorie, kategorieVar } from '../src/kategorie';

test('rechnet wie die Suite', () => {
  assert.equal(kategorie('Familie'), 2);
  assert.equal(kategorie('Arbeit'), 8);
  assert.equal(kategorie('Küche'), 8);
  assert.equal(kategorie('  familie '), 2);
});

test('liefert die Variable des Tons', () => {
  assert.equal(kategorieVar('Familie'), 'var(--saganta-kat-2)');
});
