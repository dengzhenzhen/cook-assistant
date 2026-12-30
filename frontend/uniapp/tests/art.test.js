import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dishArt } from '../src/lib/art.js'
import sample from '../src/lib/sample-meal.json' with { type: 'json' }

test('sample dishes have distinct artwork and unfamiliar names use a generic pot', () => {
  assert.deepEqual(Object.values(sample.recipes).map(dishArt), ['soup', 'eggs', 'greens'])
  assert.equal(dishArt('新菜谱'), 'pot')
  assert.equal(dishArt(), 'pot')
})

test('all hand-painted illustrations are packaged as local PNG files', () => {
  for (const kind of ['board', 'soup', 'eggs', 'greens', 'basket', 'rice', 'book', 'pot', 'tomato']) {
    const data = readFileSync(new URL('../src/static/art/' + kind + '.png', import.meta.url))
    assert.equal(data.subarray(1, 4).toString(), 'PNG')
    assert.ok(data.readUInt32BE(16) >= 250)
  }
})
