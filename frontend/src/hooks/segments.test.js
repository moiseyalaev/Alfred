import test from 'node:test'
import assert from 'node:assert/strict'
import SegmentedTranscriber, { SAMPLE_RATE, quietestPoint, toPcm16 } from './segments.js'

const seconds = (n, level = 0.5) => new Float32Array(n * SAMPLE_RATE).fill(level)
const settle = () => new Promise((resolve) => setTimeout(resolve, 5))

test('text appears while speaking and is corrected as more is heard', async () => {
  const answers = ['turn of', 'turn off the', 'Turn off the lamp.']
  const shown = []
  const t = new SegmentedTranscriber(async () => answers.shift(), (text) => shown.push(text))
  t.add(seconds(1))
  await settle()
  t.add(seconds(1))
  await settle()
  assert.equal(await t.stop(), 'Turn off the lamp.')
  assert.deepEqual(shown, ['turn of', 'turn off the', 'Turn off the lamp.'])
})

test('long speech is cut at a pause and every sample is transcribed once more', async () => {
  const final = []
  const t = new SegmentedTranscriber(async (samples) => {
    final.push(samples.length)
    return `${samples.length / SAMPLE_RATE}s`
  }, () => {})
  t.add(seconds(8))
  await settle()
  t.add(seconds(1, 0)) // the pause
  t.add(seconds(4))
  await settle()
  t.add(seconds(10))
  final.length = 0
  await settle()
  await t.stop()
  const text = t.text.split(' ').map(parseFloat)
  assert.ok(text[0] > 8 && text[0] < 9, `cut inside the pause, not at ${text[0]}`)
  assert.equal(text.reduce((a, b) => a + b), 23)
  assert.ok(Math.max(...text) <= 20)
})

test('without live text every sample is sent once', async () => {
  const sent = []
  const t = new SegmentedTranscriber(async (samples) => {
    sent.push(samples.length / SAMPLE_RATE)
    return `part ${sent.length}`
  }, () => {}, { isLive: false })
  for (let i = 0; i < 5; i++) {
    t.add(seconds(1))
    await settle()
  }
  assert.deepEqual(sent, [])
  for (let i = 0; i < 10; i++) t.add(seconds(1))
  assert.equal(await t.stop(), 'part 1 part 2')
  assert.equal(sent[0] + sent[1], 15)
})

test('one request at a time', async () => {
  let open = 0
  let most = 0
  const t = new SegmentedTranscriber(async () => {
    most = Math.max(most, ++open)
    await settle()
    open--
    return 'x'
  }, () => {})
  for (let i = 0; i < 10; i++) t.add(seconds(1))
  await t.stop()
  assert.equal(most, 1)
})

test('a failure while speaking is retried at the end', async () => {
  let calls = 0
  const t = new SegmentedTranscriber(async () => {
    if (++calls === 1) throw new Error('busy')
    return 'Close the blinds.'
  }, () => {})
  t.add(seconds(1))
  assert.equal(await t.stop(), 'Close the blinds.')
})

test('a failure at the end keeps the words already heard', async () => {
  let calls = 0
  const t = new SegmentedTranscriber(async () => {
    if (++calls > 1) throw new Error('gone')
    return 'close the'
  }, () => {})
  t.add(seconds(1))
  await settle()
  await assert.rejects(t.stop(), /gone/)
  assert.equal(t.text, 'close the')
})

test('quietestPoint and toPcm16', () => {
  const samples = seconds(12)
  samples.fill(0, 10 * SAMPLE_RATE, 10.5 * SAMPLE_RATE)
  const cut = quietestPoint(samples) / SAMPLE_RATE
  assert.ok(cut > 10 && cut < 10.5)
  assert.deepEqual([...new Int16Array(toPcm16(new Float32Array([0, 1, -1, 2])))], [0, 32767, -32767, 32767])
})
