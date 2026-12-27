import assert from 'node:assert/strict'
import test from 'node:test'
import { eventsOf, withEvent } from './replyEvents.js'

const START = { role: 'assistant', content: '', isStreaming: true }

test('events survive being cut anywhere, also inside a letter', async () => {
  const bytes = new TextEncoder().encode('data: {"text":"Café"}\n\ndata: {"done":true}\n\n')
  for (let cut = 1; cut < bytes.length; cut++) {
    const parts = [bytes.slice(0, cut), bytes.slice(cut)]
    const body = new ReadableStream({ start(c) { parts.forEach(p => c.enqueue(p)); c.close() } })
    const events = []
    for await (const event of eventsOf({ body })) events.push(event)
    assert.deepEqual(events, [{ text: 'Café' }, { done: true }])
  }
})

test('a reply is still working after its text until it says something again', () => {
  const working = [{ session_id: 's' }, { text: 'Let me look.' }, { working: 'diagnose' }].reduce(withEvent, START)
  assert.deepEqual(working, { ...START, content: 'Let me look.', working: 'diagnose' })
  const done = [{ text: ' Found it.' }, { done: true }].reduce(withEvent, working)
  assert.equal(done.content, 'Let me look. Found it.')
  assert.ok(!done.working && !done.isStreaming)
})

test('cards are kept, and several tests and actions add up', () => {
  const events = [{ tests: 1 }, { tests: 2 }, { device_action: 'a' }, { device_action: 'b' }, { solutions: { id: 'x' } }]
  const message = events.reduce(withEvent, START)
  assert.deepEqual([message.tests, message.actions, message.solutions], [[1, 2], ['a', 'b'], { id: 'x' }])
  assert.equal(START.tests, undefined)
})
