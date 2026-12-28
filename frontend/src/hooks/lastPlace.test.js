import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readPlace } from './lastPlace.js'

const START = { view: 'home', workshopTab: 'automations', workshopItem: null, phoneTab: 'chat', draftId: null, text: '' }

test('comes back to where someone was', () => {
  const place = { view: 'workshop', workshopTab: 'ideas', workshopItem: 'abc', phoneTab: 'yaml', draftId: '12', text: 'turn on' }
  assert.deepEqual(readPlace(JSON.stringify(place), true), place)
})

test('starts at home when nothing usable is stored', () => {
  for (const stored of [null, undefined, '', 'null', '{', '3']) assert.deepEqual(readPlace(stored, true), START)
})

test('a page or tab that is gone becomes the start', () => {
  assert.deepEqual(readPlace('{"view":"attic","workshopTab":"tools","phoneTab":"x"}', true), START)
})

test('the workshop is only for admins', () => {
  assert.equal(readPlace('{"view":"workshop"}', false).view, 'home')
  assert.equal(readPlace('{"view":"chat"}', false).view, 'chat')
})
