import test from 'node:test'
import assert from 'node:assert/strict'
import { foldUnchanged, markEdits } from './diffRows.js'

const same = (n) => Array.from({ length: n }, (_, i) => ({ type: 'same', text: `line ${i}` }))
const removed = (text) => ({ type: 'removed', text })
const added = (text) => ({ type: 'added', text })

test('keeps three lines around a change and folds the rest', () => {
  const parts = foldUnchanged([...same(10), added('new'), ...same(7)])
  assert.deepEqual(parts.map(p => [p.folded, p.rows.length]), [[true, 7], [false, 7], [true, 4]])
})

test('does not fold between changes that are close together', () => {
  const parts = foldUnchanged([added('a'), ...same(6), added('b')])
  assert.deepEqual(parts.map(p => p.folded), [false])
})

test('shows a gap that is too short to be worth folding', () => {
  const parts = foldUnchanged([added('a'), ...same(9), added('b')])
  assert.deepEqual(parts.map(p => [p.folded, p.rows.length]), [[false, 11]])
})

test('marks only the part of a line that changed', () => {
  const rows = markEdits([removed('  at: 07:00:00'), added('  at: 06:30:00')])
  assert.deepEqual(rows[0].parts, ['  at: 0', '7:0', '0:00'])
  assert.deepEqual(rows[1].parts, ['  at: 0', '6:3', '0:00'])
})

test('handles a repeated character that was only added to', () => {
  const rows = markEdits([removed('at: aa'), added('at: aaa')])
  assert.deepEqual(rows[1].parts, ['at: aa', 'a', ''])
})

test('leaves lines alone that have little in common', () => {
  const rows = markEdits([removed('    condition: state'), added('    alias: Lamp'), added('    extra: 1')])
  assert.ok(rows.every(r => !r.parts))
})
