import assert from 'node:assert/strict'
import { test } from 'node:test'
import { placeAt, readChatPlace, topOf } from './chatPlace.js'

const ROWS = [{ top: 20, height: 100 }, { top: 140, height: 600 }, { top: 760, height: 50 }]

test('comes back to the same line of the same message', () => {
  assert.equal(topOf(placeAt(300, ROWS), ROWS), 300)
  assert.equal(topOf(placeAt(0, ROWS), ROWS), 0)
})

test('also when the messages above changed', () => {
  const now = [{ top: 20, height: 40 }, { top: 80, height: 600 }, { top: 700, height: 50 }]
  assert.equal(topOf(placeAt(300, ROWS), now), 240)
})

test('stays inside a message that became shorter', () => {
  assert.equal(topOf(placeAt(700, ROWS), [ROWS[0], { top: 140, height: 200 }]), 340)
})

test('the end when someone was there, or their message is gone', () => {
  assert.equal(topOf({ isFollowing: true }, ROWS), null)
  assert.equal(topOf(placeAt(800, ROWS), ROWS.slice(0, 1)), null)
})

test('starts at the end when nothing usable is stored', () => {
  for (const stored of [null, '', '{', 'null', '{"isFollowing":false}']) assert.deepEqual(readChatPlace(stored), { isFollowing: true })
  const place = placeAt(300, ROWS)
  assert.deepEqual(readChatPlace(JSON.stringify(place)), place)
})
