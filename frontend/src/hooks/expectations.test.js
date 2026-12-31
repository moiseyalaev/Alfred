import test from 'node:test'
import assert from 'node:assert/strict'
import { canWait, settle } from './expectations.js'

const off = { state: 'off' }
const room = (more = {}) => ({ 'light.room': { guess: off, answeredAt: 1000, isUnknown: false, ...more } })
const home = (state, more = {}) => ({ 'light.room': { state, level: null, ...more } })

test('a light that reports late does not jump back', () => {
  const waiting = room()
  assert.equal(settle(waiting, home('on'), 2000).waiting, waiting)
  assert.deepEqual(settle(waiting, home('off'), 4000).waiting, {})
})

test('a light that never follows is shown as it is', () => {
  assert.deepEqual(settle(room(), home('on'), 6000), { waiting: {}, cameThrough: false })
  assert.deepEqual(settle(room(), {}, 6000).waiting, {})
})

test('nothing is settled before the answer', () => {
  const waiting = room({ answeredAt: null })
  assert.equal(settle(waiting, home('on'), 99000).waiting, waiting)
})

test('knows when a press without an answer was done after all', () => {
  const lost = room({ isUnknown: true })
  assert.equal(settle(lost, home('on'), 2000).cameThrough, false)
  assert.equal(settle(lost, home('off'), 25000).cameThrough, true)
  assert.equal(settle(lost, home('on'), 25000).cameThrough, false)
  const two = { ...lost, 'light.other': { guess: off, answeredAt: 1000, isUnknown: true } }
  assert.equal(settle(two, { ...home('off'), 'light.other': { state: 'on' } }, 2000).cameThrough, false)
})

test('a brightness may be rounded', () => {
  const waiting = room({ guess: { state: 'on', level: 40 } })
  assert.deepEqual(settle(waiting, home('on', { level: 41 }), 1000).waiting, {})
  assert.equal(settle(waiting, home('on', { level: 80 }), 1000).waiting, waiting)
})

test('a lock is never shown as locked for longer than the request takes', () => {
  assert.equal(canWait('lock.door', { state: 'locked' }), false)
  assert.equal(canWait('media_player.tv', { state: 'on' }), false)
  assert.equal(canWait('light.room', off), true)
  assert.equal(canWait('climate.hall', { target: 20 }), true)
})
