import { homeAssistantApp } from './webView.js'

/**
 * Whether Home Assistant's Mac app is too old to copy anything out of Alfred. Until 2026.9.1 it drops what a
 * page inside Home Assistant's copies, and says that it worked. Newer ones offer `clipboardWrite` for it.
 */
export function cannotCopy() {
  return homeAssistantApp(navigator.userAgent) === 'mac' && !window.webkit?.messageHandlers?.clipboardWrite
}

/**
 * Copies text, or returns false. The Clipboard API doesn't exist over plain http on a home network, except
 * where Home Assistant's apps add it. The older way gives the copy its text, because some copy an empty one.
 */
export async function copyText(text) {
  if (cannotCopy()) return false
  if (navigator.clipboard?.writeText) {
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
