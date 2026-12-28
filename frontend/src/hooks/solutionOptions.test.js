import test from 'node:test'
import assert from 'node:assert/strict'
import { solutionOptions } from './solutionOptions.js'

const draft = { title: 'Tidy up', description: 'D', tradeoff: 'T', yaml: 'alias: A' }
const byHand = { title: 'Unlock the door', description: 'D', tradeoff: 'T' }

test('a fix with YAML opens, and one by hand is sent by its number, never its title', () => {
  const [first, second, ...rest] = solutionOptions([byHand, draft])
  assert.equal(first.says, "Let's do option 1.")
  assert.equal(first.opens, undefined)
  assert.equal(second.opens, 2)
  assert.equal(second.says, undefined)
  assert.deepEqual(rest, [])
})

test('a fix can show what it changes, and one by hand has nothing to show', () => {
  const [first, second, third] = solutionOptions([byHand, { ...draft, existing_id: '7', kind: 'script' }, draft])
  assert.equal(first.draft, undefined)
  assert.deepEqual(second.draft, { id: '7', kind: 'script', yaml: 'alias: A' })
  assert.deepEqual(third.draft, { id: undefined, kind: 'automation', yaml: 'alias: A' })
})

test('doing several together comes last', () => {
  const options = solutionOptions([byHand, draft, draft], { numbers: [1, 2, 3], description: 'Both' })
  assert.equal(options.length, 4)
  assert.equal(options[3].title, 'Do 1, 2 and 3 together')
  assert.equal(options[3].says, "Let's do options 1, 2 and 3 together.")
  assert.equal(solutionOptions([byHand, draft], { numbers: [1, 2] })[2].title, 'Do 1 and 2 together')
})
