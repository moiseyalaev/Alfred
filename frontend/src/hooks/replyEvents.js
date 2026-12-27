/** The events of a streamed reply, one by one. */
export async function* eventsOf(resp) {
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) return
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop()
    for (const line of lines) {
      if (line.startsWith('data: ')) yield JSON.parse(line.slice(6))
    }
  }
}

/** Alfred's message after one more event of his reply. */
export function withEvent(message, data) {
  const next = { ...message }
  if (data.text) {
    next.content += data.text
    next.working = null
  }
  if (data.working) next.working = data.working
  if (data.device_action) next.actions = [...(next.actions ?? []), data.device_action]
  if (data.solutions) next.solutions = data.solutions
  if (data.setup) next.setup = data.setup
  if (data.tests) next.tests = [...(next.tests ?? []), data.tests]
  if (data.done) next.isStreaming = false
  return next
}
