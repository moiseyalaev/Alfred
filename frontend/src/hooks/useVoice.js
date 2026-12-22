import { useState, useCallback, useRef, useEffect } from 'react'

const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition

const INSECURE_MESSAGE =
  'Browsers only allow the microphone over HTTPS. Use the microphone key on your keyboard instead, or see "Voice input on a phone" in the README.'

const ERROR_MESSAGES = {
  'not-allowed': 'Microphone access is blocked. Allow it for this site in your browser settings.',
  'service-not-allowed': 'This browser does not allow speech recognition here.',
  'audio-capture': 'No microphone was found.',
  network: 'Speech recognition could not reach its online service.',
}

export default function useVoice({ onTranscript }) {
  const [isListening, setIsListening] = useState(false)
  const [voiceEnabled, setVoiceEnabled] = useState(false)
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [voiceError, setVoiceError] = useState(null)
  const recognitionRef = useRef(null)
  const synthRef = useRef(window.speechSynthesis)

  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        recognitionRef.current.abort()
      }
      synthRef.current.cancel()
    }
  }, [])

  const startListening = useCallback(() => {
    if (!SpeechRecognition) return
    // Over plain HTTP (a phone on http://<LAN IP>:8000) recognition fails without explanation
    if (!window.isSecureContext) {
      setVoiceError(INSECURE_MESSAGE)
      return
    }
    setVoiceError(null)

    const recognition = new SpeechRecognition()
    recognition.continuous = false
    recognition.interimResults = false
    recognition.lang = 'en-US'

    recognition.onresult = (event) => {
      const transcript = event.results[0][0].transcript
      onTranscript(transcript)
      setIsListening(false)
    }

    recognition.onerror = (event) => {
      setVoiceError(ERROR_MESSAGES[event.error] ?? null)
      setIsListening(false)
    }

    recognition.onend = () => {
      setIsListening(false)
    }

    recognitionRef.current = recognition
    recognition.start()
    setIsListening(true)
  }, [onTranscript])

  const clearVoiceError = useCallback(() => setVoiceError(null), [])

  const stopListening = useCallback(() => {
    if (recognitionRef.current) {
      recognitionRef.current.stop()
    }
    setIsListening(false)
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
