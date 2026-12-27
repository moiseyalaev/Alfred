import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import request, { reach, SIGNED_OUT } from './request.js'

const { fetch: realFetch, setTimeout: realSetTimeout } = globalThis
let events = []
globalThis.window = { dispatchEvent: event => events.push(event.type) }
afterEach(() => {
  Object.assign(globalThis, { fetch: realFetch, setTimeout: realSetTimeout })
  events = []
})

const withoutWaiting = () => { globalThis.setTimeout = run => realSetTimeout(run, 0) }
const expiredInHomeAssistant = () => new Response('401: Unauthorized', { status: 401 })

test('says the computer is unreachable when the connection fails', async () => {
  globalThis.fetch = async () => { throw new TypeError('Failed to fetch') }
  await assert.rejects(request('api/history'), /Can't reach Alfred/)
})

test('says the same when a proxy answers for a stopped backend', async () => {
  globalThis.fetch = async () => new Response('', { status: 502 })
  await assert.rejects(request('api/history'), /Can't reach Alfred/)
})

test("keeps the backend's own 502 message", async () => {
  globalThis.fetch = async () => Response.json({ error: 'HA rejected it' }, { status: 502 })
  await assert.rejects(request('api/history'), /HA rejected it/)
})

test('passes a cancelled request through', async () => {
  globalThis.fetch = async () => { throw new DOMException('stopped', 'AbortError') }
  await assert.rejects(reach('api/chat'), { name: 'AbortError' })
})

test("sends a request again once Home Assistant has renewed the page's sign-in", async () => {
  withoutWaiting()
  const answers = [expiredInHomeAssistant(), expiredInHomeAssistant(), Response.json({ rooms: [] })]
  const sent = []
  globalThis.fetch = async (url, options) => { sent.push([url, options.body]); return answers.shift() }
  assert.deepEqual(await request('api/chat', { body: 'hello' }), { rooms: [] })
  assert.deepEqual(sent, Array(3).fill(['api/chat', 'hello']))
  assert.deepEqual(events, [])
})

test("never asks for a password when Home Assistant's sign-in stays expired", async () => {
  withoutWaiting()
  globalThis.fetch = async () => expiredInHomeAssistant()
  await assert.rejects(request('api/home'), /reload the page/)
  assert.deepEqual(events, [])
})

test("shows the sign-in form when Alfred's own login has ended", async () => {
  let count = 0
  globalThis.fetch = async () => { count++; return Response.json({ error: 'Sign in first.' }, { status: 401 }) }
  await assert.rejects(request('api/home'), /Sign in first/)
  assert.equal(count, 1)
  assert.deepEqual(events, [SIGNED_OUT])
})
