const UNREACHABLE =
  "Can't reach Alfred. Check that the computer or Home Assistant it runs on is on, and that Tailscale is connected if you use it."

/** No answer came from the backend, so it isn't known whether it did what it was asked. */
export class Unreachable extends Error {
  constructor(options) {
    super(UNREACHABLE, options)
  }
}

const NOT_RENEWED =
  "Home Assistant's sign-in for this page has expired. If this message stays, reload the page. You don't need a password for Alfred."

const RENEWAL_WAITS_MS = [500, 1000, 2000]

/** Sent to the window when the backend no longer knows who is asking. */
export const SIGNED_OUT = 'assistant-signed-out'

async function fetchOrExplain(url, options) {
  try {
    return await fetch(url, options)
  } catch (err) {
    if (err.name === 'AbortError') throw err
    throw new Unreachable({ cause: err })
  }
}

// The backend's own errors are JSON. Without it, a proxy is answering in its place.
const isFromProxy = (resp) => !resp.headers.get('content-type')?.includes('json')

/** `fetch`, with a clear error when the backend itself can't be reached. */
export async function reach(url, options) {
  let resp = await fetchOrExplain(url, options)
  // In Home Assistant's sidebar, its sign-in for the page expires while the computer sleeps, and its page
  // renews it on waking. The backend never saw the request, so sending it again can't do anything twice.
  for (const ms of RENEWAL_WAITS_MS) {
    if (resp.status !== 401 || !isFromProxy(resp)) break
    await new Promise(resolve => setTimeout(resolve, ms))
    resp = await fetchOrExplain(url, options)
  }
  if (resp.status === 401 && isFromProxy(resp)) throw new Error(NOT_RENEWED)
  if ([502, 503, 504].includes(resp.status) && isFromProxy(resp)) throw new Unreachable()
  if (resp.status === 401 && url !== 'api/auth/login') window.dispatchEvent(new Event(SIGNED_OUT))
  return resp
}

/** Fetch JSON from the backend, or throw its error message. */
export default async function request(url, options) {
  const resp = await reach(url, options)
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) throw new Error(data.error || `Server error ${resp.status}`)
  return data
}

/** Send JSON to the backend, and return its answer or throw its error message. */
export function sendJson(method, url, body, signal) {
  return request(url, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
}
