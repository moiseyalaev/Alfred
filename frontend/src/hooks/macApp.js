import { copyText } from './copyText'
import { lineStart, wordAt } from './textKeys'
import { isHomeAssistantApp } from './webView'

// Home Assistant's Mac app is an iPad app in a window. Its web view is reported to miss double clicks and
// Cmd+C, which work in every browser: https://github.com/home-assistant/iOS/issues/4448
// Everything here only steps in when the web view itself did nothing.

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

/** Makes selecting by click and copying work in Home Assistant's Mac app. Does nothing elsewhere. */
export function helpMacApp() {
  if (!isHomeAssistantApp(navigator.userAgent) || !/Mac/.test(navigator.userAgent)) return

  let last = null // the click before: when, where, how many in a row, and what we selected
  document.addEventListener('click', (e) => {
    const isAgain = last && e.timeStamp - last.time < 500 && Math.hypot(e.clientX - last.x, e.clientY - last.y) < 6
    const clicks = isAgain ? last.clicks % 3 + 1 : 1
    const now = selectedText()
    if (clicks > 1 && (!now || now === last.selected)) selectAt(e, clicks)
    last = { time: e.timeStamp, x: e.clientX, y: e.clientY, clicks, selected: clicks > 1 ? selectedText() : '' }
  })

  let wasCopied = false
  document.addEventListener('copy', (e) => {
    const text = selectedText()
    if (!text) return
    e.clipboardData.setData('text/plain', text) // reported to be left out by the app
    e.preventDefault()
    wasCopied = true
  })
  document.addEventListener('keydown', (e) => {
    if (e.key.toLowerCase() !== 'c' || !e.metaKey || e.shiftKey || e.altKey || e.ctrlKey) return
    const text = selectedText()
    if (!text) return
    wasCopied = false
    setTimeout(() => { if (!wasCopied) copyText(text) }, 50)
  })
}
