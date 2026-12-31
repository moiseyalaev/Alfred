import test from 'node:test'
import assert from 'node:assert/strict'
import { alsoChanged, settle } from './expectations.js'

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

test('knows how each kind of device says that it followed', () => {
  const isDone = (guess, kind, state, more) => {
    const waiting = { x: { guess, answeredAt: 1000, isUnknown: false } }
    return settle(waiting, { x: { kind, state, ...more } }, 1000).waiting !== waiting
  }
  assert.ok(isDone({ state: 'locking' }, 'lock', 'locked'))
  assert.ok(!isDone({ state: 'locking' }, 'lock', 'unlocked'))
  assert.ok(isDone({ state: 'closing' }, 'cover', 'closing'))
  assert.ok(!isDone({ state: 'closing' }, 'cover', 'open'))
  assert.ok(isDone({ state: 'on' }, 'climate', 'heat'))
  assert.ok(!isDone({ state: 'on' }, 'climate', 'off'))
  assert.ok(isDone({ state: 'off' }, 'media_player', 'standby'))
  assert.ok(isDone({ state: 'paused' }, 'media_player', 'idle'))
  assert.ok(!isDone({ state: 'playing' }, 'media_player', 'paused'))
  assert.ok(isDone({ target: 21 }, 'climate', 'heat', { target: 21.5 }))
  assert.ok(!isDone({ target: 21 }, 'climate', 'heat', { target: 18 }))
})

const lamp = (state, more = {}) => ({ state, dimmable: true, members: [], ...more })
const group = (state, ...members) => lamp(state, { members })

test('a press on a group counts for the lamps in it', () => {
  const devices = { room: group('on', 'a', 'b', 'c'), a: lamp('on'), b: lamp('off'), c: lamp('unavailable'), other: lamp('on') }
  assert.deepEqual(alsoChanged(['room'], off, devices), ['room', 'a', 'b'])
  assert.deepEqual(alsoChanged(['a'], { state: 'on' }, devices), ['a'])
})

test('a group goes off with the last of its lamps', () => {
  const devices = { room: group('on', 'a', 'b'), home: group('on', 'room', 'a', 'b', 'c'), a: lamp('on'), b: lamp('on'), c: lamp('on') }
  assert.deepEqual(alsoChanged(['a'], off, devices), ['a'])
  assert.deepEqual(alsoChanged(['a', 'b'], off, devices), ['a', 'b', 'room'])
  assert.deepEqual(alsoChanged(['b'], off, { ...devices, a: lamp('off') }), ['b', 'room'])
  assert.deepEqual(alsoChanged(['room', 'c'], off, devices).sort(), ['a', 'b', 'c', 'home', 'room'])
})

test('a brightness counts only for lamps that can have one', () => {
  const devices = { room: group('on', 'a', 'plug'), a: lamp('on'), plug: lamp('on', { dimmable: false }) }
  assert.deepEqual(alsoChanged(['room'], { state: 'on', level: 40 }, devices), ['room', 'a'])
})
