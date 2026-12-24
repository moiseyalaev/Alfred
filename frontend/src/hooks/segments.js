export const SAMPLE_RATE = 16000

// The model takes at most 20 s at once (MAX_BYTES in backend/speech.py), so longer speech is
// cut into segments, at the quietest moment of the last few seconds to avoid splitting a word
const SEGMENT_SECONDS = 12
const CUT_AFTER_SECONDS = 7
const CUT_WINDOW = SAMPLE_RATE * 0.2

// Less than this is not enough new speech to be worth another look
const MIN_NEW_SECONDS = 0.5

// Where to split: the middle of the quietest 0.2 s after CUT_AFTER_SECONDS
export function quietestPoint(samples) {
  let best = samples.length
  let bestEnergy = Infinity
  for (let start = CUT_AFTER_SECONDS * SAMPLE_RATE; start + CUT_WINDOW <= samples.length; start += CUT_WINDOW / 2) {
    let energy = 0
    for (let i = start; i < start + CUT_WINDOW; i++) energy += samples[i] * samples[i]
    if (energy < bestEnergy) {
      bestEnergy = energy
      best = start + CUT_WINDOW / 2
    }
  }
  return best
}

export function toPcm16(samples) {
  const pcm = new DataView(new ArrayBuffer(samples.length * 2))
  samples.forEach((sample, i) => {
    pcm.setInt16(i * 2, Math.max(-1, Math.min(1, sample)) * 32767, true)
  })
  return pcm.buffer
}

const RETRY_MS = 1000

function concat(a, b) {
  const joined = new Float32Array(a.length + b.length)
  joined.set(a)
  joined.set(b, a.length)
  return joined
}

// Turns a growing recording into text. While isLive, the part still being spoken is transcribed again and
// again, so early guesses get corrected; finished segments are transcribed once more and kept.
// transcribe(samples) returns a promise of text. onText gets everything heard so far.
export default class SegmentedTranscriber {
  constructor(transcribe, onText, { isLive = true } = {}) {
    this.transcribe = transcribe
    this.onText = onText
    this.isLive = isLive
    this.current = new Float32Array(0) // still being spoken
    this.queue = [] // finished, waiting for their final text
    this.done = [] // final texts
    this.guess = '' // latest text of whatever is not final yet
    this.guessedLength = 0
    this.running = null
    this.stopped = false
  }

  get text() {
    return [...this.done, this.guess].filter(Boolean).join(' ')
  }

  add(samples) {
    if (this.stopped) return
    this.current = concat(this.current, samples)
    if (this.current.length >= SEGMENT_SECONDS * SAMPLE_RATE) {
      const cut = quietestPoint(this.current)
      this.queue.push(this.current.slice(0, cut))
      this.current = this.current.slice(cut)
      this.guessedLength = 0
    }
    this.#run()
  }

  // Resolves with the full text. If the last request fails, rejects; `text` still holds
  // what was heard before that.
  async stop() {
    this.stopped = true
    if (this.current.length) this.queue.push(this.current)
    await this.running
    await this.#work()
    return this.text
  }

  // One request at a time: the model can't do more, and answers stay in order
  #run() {
    if (this.running) return
    this.running = this.#work()
      // Try again shortly; if it still fails at the end, stop() reports it
      .catch(() => new Promise((resolve) => setTimeout(resolve, RETRY_MS)))
      .finally(() => { this.running = null })
  }

  async #work() {
    while (this.queue.length) {
      const text = await this.transcribe(this.queue[0])
      this.queue.shift()
      this.done.push(text)
      this.guess = ''
      this.onText(this.text)
    }
    const { current } = this
    if (this.stopped || !this.isLive || current.length - this.guessedLength < MIN_NEW_SECONDS * SAMPLE_RATE) return
    this.guessedLength = current.length
    this.guess = await this.transcribe(current)
    this.onText(this.text)
  }
}
