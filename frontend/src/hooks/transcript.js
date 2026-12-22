const words = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, '').split(/\s+/).filter(Boolean)

const startsWith = (longer, shorter) => shorter.every((word, i) => longer[i] === word)

/**
 * Turn a SpeechRecognition result list into the text spoken so far.
 *
 * Always pass the whole list and replace the previous text. Adding to it on every
 * event repeats words, because the browser resends results as it revises them.
 *
 * Chrome on Android also repeats words inside the list: each revision ("turn",
 * "turn on", "turn on the") can be its own entry marked final, with confidence 0.
 * Pass `cumulative` there to keep only the last revision. Elsewhere entries are
 * separate stretches of speech, and saying the same thing twice is legitimate.
 */
export function joinResults(results, { cumulative = false } = {}) {
  let parts = []
  const heard = Array.from(results).filter(result => result[0].transcript.trim())
  heard.forEach((result, i) => {
    const { transcript, confidence } = result[0]
    if (cumulative) {
      const revision = result.isFinal && confidence === 0 && i < heard.length - 1
      if (revision) return
      const spoken = words(transcript)
      const soFar = words(parts.map(p => p.text).join(' '))
      if (startsWith(spoken, soFar)) parts = [] // repeats everything before it
    }
    parts.push({ text: transcript, isFinal: result.isFinal })
  })

  let text = ''
  parts.forEach((part, i) => {
    // Interim entries carry their own spaces; finished ones don't always
    const needsSpace = i > 0 && (cumulative || parts[i - 1].isFinal)
    text += (needsSpace && !/\s$/.test(text) && !/^\s/.test(part.text) ? ' ' : '') + part.text
  })
  return text.trim()
}

/** Put dictated words after whatever is already in the message box. */
export function appendSpoken(existing, spoken) {
  if (!spoken) return existing
  if (!existing || /\s$/.test(existing)) return existing + spoken
  return `${existing} ${spoken}`
}
