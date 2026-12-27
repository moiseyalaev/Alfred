import test from 'node:test'
import assert from 'node:assert/strict'
import staysAtEnd from './staysAtEnd.js'

const box = (scrollTop, scrollHeight = 1000) => ({ scrollTop, scrollHeight, clientHeight: 400 }) // ends at 600

test('even a small move up lets go of the end', () => {
  assert.equal(staysAtEnd(true, 600, box(595)), false)
})

test('new text below does not let go', () => {
  assert.equal(staysAtEnd(true, 600, box(600, 1500)), true)
  assert.equal(staysAtEnd(true, 600, box(700, 1500)), true)
})

test('text that got shorter does not let go', () => {
  assert.equal(staysAtEnd(true, 600, box(550, 950)), true)
})

test('someone reading further up is left alone until they are back near the end', () => {
  assert.equal(staysAtEnd(false, 200, box(200, 1500)), false)
  assert.equal(staysAtEnd(false, 200, box(400)), false)
  assert.equal(staysAtEnd(false, 400, box(570)), true)
})
