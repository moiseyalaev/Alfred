const CONTEXT = 3 // unchanged lines kept around each change, as on GitHub
const SHORT = 3   // a gap this small is shown, not folded

/** Splits rows into { rows } to show and { rows, folded: true } for long unchanged stretches. */
export function foldUnchanged(rows) {
  const near = rows.map(() => false)
  rows.forEach((row, i) => {
    if (row.type !== 'same') near.fill(true, Math.max(0, i - CONTEXT), i + CONTEXT + 1)
  })
  const parts = []
  for (let i = 0; i < rows.length;) {
    let end = i
    while (end < rows.length && near[end] === near[i]) end++
    const folded = !near[i] && end - i > SHORT
    if (!folded && parts.at(-1)?.folded === false) parts.at(-1).rows.push(...rows.slice(i, end))
    else parts.push({ folded, rows: rows.slice(i, end) })
    i = end
  }
  return parts
}

// Marks the part of a line that differs from the line it replaced: [before, changed, after]
function split(text, other) {
  const max = Math.min(text.length, other.length)
  let start = 0
  while (start < max && text[start] === other[start]) start++
  let end = 0
  while (end < max - start && text.at(-1 - end) === other.at(-1 - end)) end++
  return [text.slice(0, start), text.slice(start, text.length - end), text.slice(text.length - end)]
}

/** Adds `parts` to lines that were edited rather than replaced as a whole. */
export function markEdits(rows) {
  const marked = [...rows]
  for (let i = 0; i < rows.length;) {
    let added = i
    while (rows[added]?.type === 'removed') added++
    let end = added
    while (rows[end]?.type === 'added') end++
    for (let n = 0; i + n < added && added + n < end; n++) {
      const before = rows[i + n]
      const after = rows[added + n]
      const parts = split(after.text, before.text)
      const shared = (parts[0].trimStart() + parts[2]).length
      if (shared * 2 < Math.min(before.text.trim().length, after.text.trim().length)) continue
      marked[i + n] = { ...before, parts: split(before.text, after.text) }
      marked[added + n] = { ...after, parts }
    }
    i = Math.max(end, i + 1)
  }
  return marked
}
