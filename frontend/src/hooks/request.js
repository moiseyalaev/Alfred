/** Fetch JSON from the backend, or throw its error message. */
export default async function request(url, options) {
  const resp = await fetch(url, options)
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) throw new Error(data.error || `Server error ${resp.status}`)
  return data
}
