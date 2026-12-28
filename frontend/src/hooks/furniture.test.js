import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { modelsOf } from './furniture.js'

const KINDS = ['bed', 'sofa', 'chair', 'table', 'desk', 'tv', 'mediawall', 'cabinet', 'shelf', 'rack', 'cupboard', 'display', 'clothes', 'counter', 'sink', 'stove', 'fridge', 'washer', 'toilet', 'bath', 'shower', 'plant', 'tree', 'rug']
const piece = (more) => ({ floor: 0, x: 1, y: 2, w: 1.6, h: 2, ...more })

test('every kind has its models in the file, and stays where the map has it', () => {
  const file = readFileSync(new URL('../assets/furniture.glb', import.meta.url))
  const names = new Set(JSON.parse(file.subarray(20, 20 + file.readUInt32LE(12)).toString()).nodes.map(n => n.name))
  for (const kind of KINDS) {
    for (const back of ['top', 'right', 'bottom', 'left']) {
      const models = modelsOf(piece({ kind, back }))
      assert.ok(models.length > 0, kind)
      for (const m of models) {
        assert.ok(names.has(m.model), m.model)
        const [w, h] = m.turn % 2 ? [m.deep, m.wide] : [m.wide, m.deep]
        assert.ok(m.x - w / 2 > 0.999 && m.x + w / 2 < 2.601 && m.y - h / 2 > 1.999 && m.y + h / 2 < 4.001, `${kind} ${back}`)
      }
    }
  }
})

test('takes the model that needs the least stretching', () => {
  const named = more => modelsOf(piece(more)).map(m => m.model)
  assert.deepEqual(named({ kind: 'bed', w: 1 }), ['bed1'])
  assert.deepEqual(named({ kind: 'bed', back: 'left', w: 2, h: 1.6 }), ['bed2'])
  assert.deepEqual(named({ kind: 'sofa', w: 2.2 }), ['sofa3'])
  assert.deepEqual(named({ kind: 'table', round: true }), ['roundtable'])
})

test('a long counter is a row, and a sink sits in the middle of one', () => {
  assert.equal(modelsOf(piece({ kind: 'counter', w: 1.8 })).length, 3)
  assert.deepEqual(modelsOf(piece({ kind: 'sink', w: 1.8 })).map(m => m.model), ['counter', 'sink', 'counter'])
})

test('something else is only a box', () => {
  assert.deepEqual(modelsOf(piece({ kind: 'box' })), [])
  assert.deepEqual(modelsOf(piece({})), [])
})
