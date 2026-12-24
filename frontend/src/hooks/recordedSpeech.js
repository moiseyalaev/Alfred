import SegmentedTranscriber, { SAMPLE_RATE, toPcm16 } from './segments'

// Which of our own engines there are: { local, home_assistant }
export async function findEngines() {
  try {
    const response = await fetch('api/speech')
    return response.ok ? await response.json() : {}
  } catch {
    return {}
  }
}

// People tap Stop on their last word, so keep recording a moment longer
const TAIL_MS = 250

async function transcribe(engine, samples) {
  const response = await fetch(`api/speech?engine=${engine}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: toPcm16(samples),
  })
  const body = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(body.error || 'Speech recognition did not answer.')
  return body.text
}

// Has the backend load the local model, which takes a few seconds after a quiet spell
export function warmUp() {
  transcribe('local', new Float32Array(0)).catch(() => {}) // the first real request reports problems
}

// Records the microphone and has the backend turn it into text. Resolves once recording.
// onText gets the words so far, only while the local engine is used. onEnded is called if the microphone goes away by itself.
export default async function record({ engine, onText, onEnded }) {
  // Created before waiting for permission, while the tap still counts as the user's action
  const context = new AudioContext({ sampleRate: SAMPLE_RATE })
  const isLocal = engine === 'local'
  if (isLocal) warmUp()
  let stream
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } })
    await context.audioWorklet.addModule('recorder-worklet.js')
    await context.resume()
  } catch (error) {
    stream?.getTracks().forEach((track) => track.stop())
    context.close()
    throw error
  }

  const transcriber = new SegmentedTranscriber((samples) => transcribe(engine, samples), onText, {
    // Home Assistant may pass the audio to a cloud service, so each part is sent there only once
    isLive: isLocal,
  })
  const recorder = new AudioWorkletNode(context, 'recorder', { numberOfOutputs: 0, channelCount: 1, channelCountMode: 'explicit' })
  recorder.port.onmessage = ({ data }) => transcriber.add(data)
  context.createMediaStreamSource(stream).connect(recorder)
  stream.getTracks()[0].onended = onEnded

  const release = () => {
    stream.getTracks().forEach((track) => track.stop())
    context.close()
  }
  return {
    // What was heard, and the error if the end of it could not be transcribed
    async stop() {
      await new Promise((resolve) => setTimeout(resolve, TAIL_MS))
      release()
      try {
        return { text: await transcriber.stop() }
      } catch (error) {
        return { text: transcriber.text, error }
      }
    },
    abort: release,
  }
}
