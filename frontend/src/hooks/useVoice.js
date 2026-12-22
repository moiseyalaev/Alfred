import { useState, useCallback, useRef, useEffect } from 'react'
import { joinResults } from './transcript'
import recordLocally, { isLocalSpeechAvailable, warmUp } from './localSpeech'

const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition

const IS_ANDROID = /Android/i.test(navigator.userAgent)

// The browser may still correct the last words after Stop; don't wait longer than this
const STOP_TIMEOUT_MS = 1500

const INSECURE_MESSAGE =
  'Browsers only allow the microphone over HTTPS. Use the microphone key on your keyboard instead, or see "Voice input on a phone" in the README.'

const ERROR_MESSAGES = {
  'not-allowed': 'Microphone access is blocked. Allow it for this site in your browser settings.',
  'service-not-allowed': 'This browser does not allow speech recognition here.',
  'no-speech': "I didn't hear anything. Tap the microphone to try again.",
  'audio-capture': 'No microphone was found.',
  network: 'Speech recognition could not reach its online service.',
}

// The same problems as reported by getUserMedia
const MICROPHONE_ERRORS = {
  NotAllowedError: ERROR_MESSAGES['not-allowed'],
  NotFoundError: ERROR_MESSAGES['audio-capture'],
}

const ENGINE_KEY = 'speech_engine' // 'browser' or 'local'

export default function useVoice() {
  const [isListening, setIsListening] = useState(false)
  const [transcript, setTranscript] = useState('') // words heard so far, while listening
  const [voiceEnabled, setVoiceEnabled] = useState(false)
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [voiceError, setVoiceError] = useState(null)
  const [isFinishing, setIsFinishing] = useState(false) // stopped, last words still coming
  const [localAvailable, setLocalAvailable] = useState(false)
  const [chosenEngine, setChosenEngine] = useState(() => localStorage.getItem(ENGINE_KEY))
  const recognitionRef = useRef(null) // { stop, abort } while listening
  const stopTimerRef = useRef(null)
  const synthRef = useRef(window.speechSynthesis)

  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        recognitionRef.current.abort()
      }
      synthRef.current.cancel()
    }
  }, [])

  useEffect(() => {
    isLocalSpeechAvailable().then(setLocalAvailable)
  }, [])

  const speechEngine = localAvailable && (chosenEngine === 'local' || !SpeechRecognition) ? 'local' : 'browser'

  const setSpeechEngine = useCallback((engine) => {
    localStorage.setItem(ENGINE_KEY, engine)
    setChosenEngine(engine)
    if (engine === 'local') warmUp()
  }, [])

  const listenLocally = useCallback(async (onDone) => {
    let recording = null
    let ending = false
    const stop = async () => {
      if (ending) return
      ending = true
      setIsFinishing(true)
      const { text, error } = recording ? await recording.stop() : { text: '' }
      if (error) setVoiceError(error.message)
      else if (recording && !text) setVoiceError(ERROR_MESSAGES['no-speech'])
      recognitionRef.current = null
      setIsListening(false)
      setIsFinishing(false)
      setTranscript('')
      if (text) onDone(text)
    }
    const abort = () => {
      ending = true
      recording?.abort()
    }

    recognitionRef.current = { stop, abort }
    setTranscript('')
    setIsListening(true)
    try {
      const started = await recordLocally({
        onText: (text) => { if (recognitionRef.current) setTranscript(text) },
        onEnded: stop,
      })
      if (ending) started.abort() // stopped while the browser was asking for permission
      else recording = started
    } catch (error) {
      setVoiceError(MICROPHONE_ERRORS[error.name] ?? 'The microphone could not be started.')
      stop()
    }
  }, [])

  // onDone gets the words once listening ends. Nothing is sent from here.
  const startListening = useCallback((onDone) => {
    if (recognitionRef.current || (speechEngine === 'browser' && !SpeechRecognition)) return
    // Over plain HTTP (a phone on http://<LAN IP>:8000) recognition fails without explanation
    if (!window.isSecureContext) {
      setVoiceError(INSECURE_MESSAGE)
      return
    }
    setVoiceError(null)

    synthRef.current.cancel() // or the microphone picks up the reply being read aloud

    if (speechEngine === 'local') {
      listenLocally(onDone)
      return
    }

    const recognition = new SpeechRecognition()
    // Android ends at the first pause whatever this says, and repeats words when it is on
    recognition.continuous = !IS_ANDROID
    recognition.interimResults = true
    recognition.lang = 'en-US'

    let spoken = ''
    let finished = false
    // Runs once, however listening ends: Stop, a pause on Android, or an error
    const finish = () => {
      if (finished) return
      finished = true
      clearTimeout(stopTimerRef.current)
      recognitionRef.current = null
      setIsListening(false)
      setTranscript('')
      if (spoken) onDone(spoken)
    }

    recognition.onresult = (event) => {
      if (finished) return
      spoken = joinResults(event.results, { cumulative: IS_ANDROID })
      setTranscript(spoken)
    }

    recognition.onerror = (event) => {
      if (!finished) setVoiceError(ERROR_MESSAGES[event.error] ?? null)
    }

    recognition.onend = finish

    const stop = () => {
      recognition.stop() // delivers the last words, then onend
      clearTimeout(stopTimerRef.current)
      stopTimerRef.current = setTimeout(() => {
        finish()
        recognition.abort()
      }, STOP_TIMEOUT_MS)
    }

    recognitionRef.current = { stop, abort: () => recognition.abort() }
    recognition.start()
    setTranscript('')
    setIsListening(true)
  }, [speechEngine, listenLocally])

  const clearVoiceError = useCallback(() => setVoiceError(null), [])

  const stopListening = useCallback(() => {
    recognitionRef.current?.stop()
  }, [])

  const speak = useCallback((text) => {
    if (!voiceEnabled) return

    synthRef.current.cancel()
    const utterance = new SpeechSynthesisUtterance(text)
    utterance.rate = 1.05
    utterance.pitch = 1
    utterance.onstart = () => setIsSpeaking(true)
    utterance.onend = () => setIsSpeaking(false)
    utterance.onerror = () => setIsSpeaking(false)
    synthRef.current.speak(utterance)
  }, [voiceEnabled])

  const stopSpeaking = useCallback(() => {
    synthRef.current.cancel()
    setIsSpeaking(false)
  }, [])

  return {
    isListening,
    isFinishing,
    transcript,
    voiceError,
    clearVoiceError,
    voiceEnabled,
    isSpeaking,
    hasRecognition: !!SpeechRecognition || localAvailable,
    // Only worth asking when there is something to choose between
    canChooseEngine: !!SpeechRecognition && localAvailable,
    speechEngine,
    setSpeechEngine,
    setVoiceEnabled,
    startListening,
    stopListening,
    speak,
    stopSpeaking,
  }
}
