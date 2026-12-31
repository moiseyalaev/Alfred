// What the keys do in a text box. Everything that isn't handled here is left to the browser,
// so that selecting, moving by words and undo work as they do everywhere else.

const INDENT = '  '

/** Whether a key only finishes a character, such as Enter while writing Japanese or an accent. */
export function isComposing(e) {
  return e.isComposing || e.keyCode === 229 // Safari ends the composition before the key arrives
}

/** Whether a key is pressed together with another that gives it a different meaning in a text box. */
export function hasModifier(e) {
  return e.shiftKey || e.altKey || e.ctrlKey || e.metaKey
}

/** Enter sends. With Shift or Option it starts a new line. */
export function sendsMessage(e) {
  return e.key === 'Enter' && !e.shiftKey && !e.altKey && !isComposing(e)
}

/** Whether someone is in the middle of writing something. */
export function isWriting() {
  const focused = document.activeElement
  return !!focused?.matches('input, textarea') && !!focused.value
}

/** Where the line with a position starts. */
export const lineStart = (text, position) => position && text.lastIndexOf('\n', position - 1) + 1

/**
 * What Tab, or Shift+Tab with `isBack`, does to text with a selection: the part to replace, what with, and
 * the selection after it. Several lines move together. Null if there is nothing to do.
 */
export function indent(text, start, end, isBack) {
  const selected = text.slice(start, end)
  if (!isBack && !selected.includes('\n')) {
    const caret = start + INDENT.length
    return { from: start, to: end, insert: INDENT, start: caret, end: caret }
  }
  const from = lineStart(text, start)
  // A selection that ends at the start of a line doesn't include that line
  const last = selected.endsWith('\n') ? end - 1 : end
  const lineEnd = text.indexOf('\n', last)
  const to = lineEnd === -1 ? text.length : lineEnd
  const lines = text.slice(from, to).split('\n')
  const changed = lines.map(line => isBack ? line.replace(/^ {1,2}/, '') : line && INDENT + line)
  const insert = changed.join('\n')
  if (insert === text.slice(from, to)) return null
  const byFirst = changed[0].length - lines[0].length
  const byAll = insert.length - (to - from)
  const newStart = Math.max(from, start + byFirst)
  return { from, to, insert, start: newStart, end: Math.max(newStart, end + byAll) }
}

/** Tab in a text box for code. It changes the text the way typing does, so that undo takes it back. */
export function handleTab(e) {
  if (e.key !== 'Tab' || e.altKey || e.ctrlKey || e.metaKey) return
  e.preventDefault()
  const el = e.target
  const change = indent(el.value, el.selectionStart, el.selectionEnd, e.shiftKey)
  if (!change) return
  el.setSelectionRange(change.from, change.to)
  document.execCommand(change.insert ? 'insertText' : 'delete', false, change.insert)
  el.setSelectionRange(change.start, change.end)
}

/** Where the word around a position in a text starts and ends. */
export function wordAt(text, position) {
  const parts = [...new Intl.Segmenter(undefined, { granularity: 'word' }).segment(text)]
  let i = parts.findIndex(p => position < p.index + p.segment.length)
  if (i === -1) i = parts.length - 1
  // Just behind a word counts as in it
  if (i > 0 && !parts[i].isWordLike && parts[i].index === position && parts[i - 1].isWordLike) i -= 1
  return parts[i] ? [parts[i].index, parts[i].index + parts[i].segment.length] : [0, 0]
}

const ARROWS = { ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'backward', ArrowDown: 'forward' }

/**
 * What a Mac does with an arrow key, Backspace or Delete in a text box: how far it goes and which way, and
 * whether it selects or deletes that. Null for keys that aren't pressed with Shift, Option or Command.
 */
export function macMove(e) {
  const isDelete = e.key === 'Backspace' || e.key === 'Delete'
  const direction = isDelete ? (e.key === 'Delete' ? 'right' : 'left') : ARROWS[e.key]
  if (!direction || (e.altKey && e.metaKey) || (e.ctrlKey && !e.altKey)) return null
  const isUpOrDown = direction === 'backward' || direction === 'forward'
  let by
  if (e.altKey) by = isUpOrDown ? 'paragraphboundary' : 'word'
  else if (e.metaKey) by = isUpOrDown ? 'documentboundary' : 'lineboundary'
  else if (e.shiftKey && !isDelete) by = isUpOrDown ? 'line' : 'character'
  else return null
  return { by, direction, action: isDelete ? 'delete' : e.shiftKey ? 'extend' : 'move' }
}

/** Does what `macMove` says in the text box that has the focus. */
export function handleMacMove(e) {
  const move = !isComposing(e) && macMove(e)
  if (!move) return
  e.preventDefault()
  const el = e.target
  const selection = window.getSelection()
  const place = () => `${el.selectionStart} ${el.selectionEnd}`
  const before = place()
  if (move.action === 'delete') {
    if (el.selectionStart === el.selectionEnd) selection.modify('extend', move.direction, move.by)
    if (el.selectionStart !== el.selectionEnd) document.execCommand('delete')
    return
  }
  selection.modify(move.action, move.direction, move.by)
  // Already at the end of a paragraph: on to the end of the next one
  if (move.by === 'paragraphboundary' && place() === before) {
    selection.modify(move.action, move.direction, 'character')
    selection.modify(move.action, move.direction, move.by)
  }
}
