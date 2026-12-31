import { copyText } from './copyText'
import { handleMacMove, lineStart, wordAt } from './textKeys'
import { homeAssistantApp } from './webView'

// Home Assistant's Mac app is an iPad app in a window. Its web view is reported to miss double clicks and
// keys that work in every browser: https://github.com/home-assistant/iOS/issues/4448
// Cmd+C, Cmd+X and Cmd+V never reach the page: the app takes them, and since 2026.8.0 it also looks for
// selected text in pages inside Home Assistant's, such as this one.

const isField = (el) => el.matches?.('textarea, input:not([type=checkbox], [type=radio], [type=range], [type=password])')

/** The text that is selected, in a text box or on the page. */
function selectedText() {
  const el = document.activeElement
  if (el && isField(el) && el.selectionStart !== el.selectionEnd) return el.value.slice(el.selectionStart, el.selectionEnd)
  return String(window.getSelection())
}

/** Selects the word where someone clicked twice, or the paragraph after a third click. */
function selectAt(e, clicks) {
  if (isField(e.target)) {
    const { value, selectionStart: at } = e.target
    const [start, end] = clicks === 2 ? wordAt(value, at) : [lineStart(value, at), (value + '\n').indexOf('\n', at)]
    e.target.setSelectionRange(start, end)
    return
  }
  if (e.target.closest('button, a, summary, label, svg, [role=button]')) return
  const range = document.caretRangeFromPoint?.(e.clientX, e.clientY)
  if (range?.startContainer.nodeType !== Node.TEXT_NODE) return
  if (clicks === 2) {
    const [start, end] = wordAt(range.startContainer.data, range.startOffset)
    range.setStart(range.startContainer, start)
    range.setEnd(range.startContainer, end)
  } else {
    range.selectNodeContents(range.startContainer.parentElement.closest('p, li, td, pre, div'))
  }
  const selection = window.getSelection()
  selection.removeAllRanges()
  selection.addRange(range)
}

/** Makes selecting, moving by keys and copying work in Home Assistant's Mac app. Does nothing elsewhere. */
export function helpMacApp() {
  if (homeAssistantApp(navigator.userAgent) !== 'mac') return

  let last = null // the click before: when, where, how many in a row, and what we selected
  document.addEventListener('click', (e) => {
    const isAgain = last && e.timeStamp - last.time < 500 && Math.hypot(e.clientX - last.x, e.clientY - last.y) < 6
    const clicks = isAgain ? last.clicks % 3 + 1 : 1
    const now = selectedText()
    if (clicks > 1 && (!now || now === last.selected)) selectAt(e, clicks)
    last = { time: e.timeStamp, x: e.clientX, y: e.clientY, clicks, selected: clicks > 1 ? selectedText() : '' }
  })

  document.addEventListener('copy', (e) => {
    const text = selectedText()
    if (!text) return
    e.clipboardData.setData('text/plain', text) // reported to be left out by the app
    e.preventDefault()
  })
  document.addEventListener('keydown', (e) => {
    if (e.defaultPrevented) return
    if (e.key === 'c' && e.ctrlKey && !e.metaKey && !e.altKey) { // as on other computers
      const text = selectedText()
      if (text) copyText(text)
    } else if (isField(e.target)) {
      handleMacMove(e)
    }
  })
}
