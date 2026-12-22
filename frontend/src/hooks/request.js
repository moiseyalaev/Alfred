const UNREACHABLE =
  "Can't reach the assistant. Check that the computer or Home Assistant it runs on is on, and that Tailscale is connected if you use it."

/** `fetch`, with a clear error when the backend itself can't be reached. */
export async function reach(url, options) {
  let resp
  try {
    resp = await fetch(url, options)
  } catch (err) {
    if (err.name === 'AbortError') throw err
    throw new Error(UNREACHABLE, { cause: err })
  }
  // The backend's own errors are JSON. Without it, a proxy is answering for a stopped backend.
  const isJson = resp.headers.get('content-type')?.includes('json')
  if ([502, 503, 504].includes(resp.status) && !isJson) throw new Error(UNREACHABLE)
  return resp
}

/** Fetch JSON from the backend, or throw its error message. */
export default async function request(url, options) {
  const resp = await reach(url, options)
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) throw new Error(data.error || `Server error ${resp.status}`)
  return data
}
