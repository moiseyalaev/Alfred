import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import request, { reach } from './request.js'

const realFetch = globalThis.fetch
afterEach(() => { globalThis.fetch = realFetch })

test('says the computer is unreachable when the connection fails', async () => {
  globalThis.fetch = async () => { throw new TypeError('Failed to fetch') }
  await assert.rejects(request('/api/history'), /Can't reach the assistant/)
})

test('says the same when a proxy answers for a stopped backend', async () => {
  globalThis.fetch = async () => new Response('', { status: 502 })
  await assert.rejects(request('/api/history'), /Can't reach the assistant/)
})

test("keeps the backend's own 502 message", async () => {
  globalThis.fetch = async () => Response.json({ error: 'HA rejected it' }, { status: 502 })
  await assert.rejects(request('/api/history'), /HA rejected it/)
})

test('passes a cancelled request through', async () => {
  globalThis.fetch = async () => { throw new DOMException('stopped', 'AbortError') }
  await assert.rejects(reach('/api/chat'), { name: 'AbortError' })
})
