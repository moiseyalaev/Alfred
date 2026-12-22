import { useState, useCallback, useRef, useEffect } from 'react'
import { joinResults } from './transcript'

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

export default function useVoice() {
  const [isListening, setIsListening] = useState(false)
  const [transcript, setTranscript] = useState('') // words heard so far, while listening
  const [voiceEnabled, setVoiceEnabled] = useState(false)
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [voiceError, setVoiceError] = useState(null)
  const recognitionRef = useRef(null) // { recognition, finish } while listening
  const stopTimerRef = useRef(null)
  const synthRef = useRef(window.speechSynthesis)

  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        recognitionRef.current.recognition.abort()
      }
      synthRef.current.cancel()
    }
  }, [])

  // onDone gets the words once listening ends. Nothing is sent from here.
  const startListening = useCallback((onDone) => {
    if (!SpeechRecognition || recognitionRef.current) return
    // Over plain HTTP (a phone on http://<LAN IP>:8000) recognition fails without explanation
    if (!window.isSecureContext) {
      setVoiceError(INSECURE_MESSAGE)
      return
    }
    setVoiceError(null)

    synthRef.current.cancel() // or the microphone picks up the reply being read aloud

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

    recognitionRef.current = { recognition, finish }
    recognition.start()
    setTranscript('')
    setIsListening(true)
  }, [])

  const clearVoiceError = useCallback(() => setVoiceError(null), [])

  const stopListening = useCallback(() => {
    if (!recognitionRef.current) return
    const { recognition, finish } = recognitionRef.current
    recognition.stop() // delivers the last words, then onend
    clearTimeout(stopTimerRef.current)
    stopTimerRef.current = setTimeout(() => {
      finish()
      recognition.abort()
    }, STOP_TIMEOUT_MS)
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
    transcript,
    voiceError,
    clearVoiceError,
    voiceEnabled,
    isSpeaking,
    hasRecognition: !!SpeechRecognition,
    setVoiceEnabled,
    startListening,
    stopListening,
    speak,
    stopSpeaking,
  }
}
