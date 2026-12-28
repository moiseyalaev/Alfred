import assert from 'node:assert/strict'
import test from 'node:test'
import { messageText } from './copyText.js'

test('a plain message is copied as it is', () => {
  assert.equal(messageText({ content: 'Turn **off** the lamp' }), 'Turn **off** the lamp')
})

test('suggested fixes and what was done are copied in the order they are shown', () => {
  const text = messageText({
    actions: [{ ok: true, text: 'Desk lamp: off' }],
    solutions: { problem: 'It waits too long.', solutions: [{ title: 'Wait less', description: 'One minute.' }, { title: 'Use motion', description: 'No wait.' }] },
    content: 'I would take the first.',
  })
  assert.equal(text, 'Desk lamp: off\n\nIt waits too long.\n\n1. Wait less: One minute.\n2. Use motion: No wait.\n\nI would take the first.')
})
