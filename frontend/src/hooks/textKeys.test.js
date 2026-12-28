import assert from 'node:assert/strict'
import test from 'node:test'
import { indent, sendsMessage, wordAt } from './textKeys.js'

/** Presses Tab in text where [ and ] mark the selection, or | the caret. */
function tab(marked, isBack = false) {
  const text = marked.replace(/[[\]|]/g, '')
  const start = marked.search(/[[|]/)
  const end = marked.includes('|') ? start : marked.indexOf(']') - 1
  const c = indent(text, start, end, isBack)
  if (!c) return null
  const after = text.slice(0, c.from) + c.insert + text.slice(c.to)
  return c.start === c.end
    ? `${after.slice(0, c.start)}|${after.slice(c.start)}`
    : `${after.slice(0, c.start)}[${after.slice(c.start, c.end)}]${after.slice(c.end)}`
}

test('Tab adds two spaces where the caret is', () => {
  assert.equal(tab('a: |b'), 'a:   |b')
  assert.equal(tab('a: [b]c'), 'a:   |c')
})

test('Tab moves all selected lines, and keeps them selected', () => {
  assert.equal(tab('a:\n[b: 1\nc: 2]\nd: 3'), 'a:\n  [b: 1\n  c: 2]\nd: 3')
  assert.equal(tab('a: [1\n\nb]: 2'), '  a: [1\n\n  b]: 2')
})

test('a line that the selection only touches stays', () => {
  assert.equal(tab('[a: 1\n]b: 2'), '  [a: 1\n]b: 2')
})

test('Shift+Tab takes the spaces away again', () => {
  assert.equal(tab('a:\n  b: |1', true), 'a:\nb: |1')
  assert.equal(tab('  [b: 1\n  c: 2]', true), '[b: 1\nc: 2]')
  assert.equal(tab('a:\n |   b', true), 'a:\n|  b')
  assert.equal(tab(' |', true), '|')
})

test('Shift+Tab does nothing on a line without spaces', () => {
  assert.equal(tab('a: |1', true), null)
})

test('Enter sends, unless it starts a new line or finishes a character', () => {
  assert.equal(sendsMessage({ key: 'Enter' }), true)
  assert.equal(sendsMessage({ key: 'Enter', metaKey: true }), true)
  assert.equal(sendsMessage({ key: 'Enter', shiftKey: true }), false)
  assert.equal(sendsMessage({ key: 'Enter', altKey: true }), false)
  assert.equal(sendsMessage({ key: 'Enter', isComposing: true }), false)
  assert.equal(sendsMessage({ key: 'Enter', keyCode: 229 }), false)
})

test('finds the word around a position, also just behind it', () => {
  const text = "don't turn off, please"
  const word = (at) => text.slice(...wordAt(text, at))
  assert.equal(word(2), "don't")
  assert.equal(word(6), 'turn')
  assert.equal(word(14), 'off')
  assert.equal(word(text.length), 'please')
  assert.deepEqual(wordAt('', 0), [0, 0])
})
