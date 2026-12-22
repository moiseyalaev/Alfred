/* global AudioWorkletProcessor, registerProcessor */
// Passes microphone samples to the page in blocks of about 0.13 s at 16 kHz
class Recorder extends AudioWorkletProcessor {
  constructor() {
    super()
    this.block = new Float32Array(2048)
    this.length = 0
  }

  process([input]) {
    const samples = input[0]
    if (!samples) return true
    this.block.set(samples, this.length)
    this.length += samples.length
    if (this.length === this.block.length) {
      this.port.postMessage(this.block)
      this.length = 0
    }
    return true
  }
}

registerProcessor('recorder', Recorder)
