/**
 * Copies text, or returns false. The Clipboard API doesn't exist over plain http on a home network, and
 * Home Assistant's Mac app is known to copy an empty text, so the copy itself is given the text.
 */
export async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch { /* not allowed here, so the older way */ }
  }
  const focused = document.activeElement
  const el = document.createElement('textarea')
  el.value = text
  el.readOnly = true // or a phone opens its keyboard
  el.style.cssText = 'position: fixed; top: 0; opacity: 0'
  document.body.append(el)
  el.focus({ preventScroll: true })
  el.setSelectionRange(0, text.length)
  let isGiven = false
  const give = (e) => {
    e.clipboardData.setData('text/plain', text)
    e.preventDefault()
    e.stopImmediatePropagation()
    isGiven = true
  }
  document.addEventListener('copy', give, true)
  try {
    return document.execCommand('copy') && isGiven
  } finally {
    document.removeEventListener('copy', give, true)
    el.remove()
    focused?.focus({ preventScroll: true })
  }
}

/** A message as text, with the fixes it suggests. */
export function messageText({ content, solutions, actions }) {
  return [
    actions?.map(a => a.text).join('\n'),
    solutions?.problem,
    solutions?.solutions.map((s, i) => `${i + 1}. ${s.title}: ${s.description}`).join('\n'),
    content,
  ].filter(Boolean).join('\n\n')
}
