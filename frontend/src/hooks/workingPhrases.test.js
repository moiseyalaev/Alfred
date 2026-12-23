import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { phrasesFor } from './workingPhrases.js'

test('thinking starts with a plain word before the playful ones', () => {
  assert.equal(phrasesFor(undefined)[0], 'Thinking')
  assert.deepEqual(phrasesFor('thinking'), phrasesFor(null))
})

test('a tool without a phrase counts as thinking', () => {
  assert.deepEqual(phrasesFor('some_new_tool'), phrasesFor(null))
  assert.deepEqual(phrasesFor('constructor'), phrasesFor(null))
})

test('every tool Claude has says what it is doing', () => {
  const source = ['tools.py', 'devices.py']
    .map(file => readFileSync(new URL(`../../../backend/${file}`, import.meta.url), 'utf8')).join('\n')
  const names = [...source.matchAll(/^ {4}(?: {4})?"name": "(\w+)",$/gm)].map(m => m[1])
  assert.ok(names.includes('hand_off') && names.includes('control_device'))
  for (const name of names) assert.equal(phrasesFor(name).length, 1, `${name} has no phrase`)
})
