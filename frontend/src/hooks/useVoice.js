import { useState, useCallback, useRef, useEffect } from 'react'
import { joinResults } from './transcript'
import record, { findEngines, warmUp } from './recordedSpeech'
import { homeAssistantApp, isWebView } from './webView'

// Pages shown inside another app have it too, but it depends on the phone's default recognizer.
// That can be Home Assistant's own, which refuses every request.
const SpeechRecognition = isWebView(navigator.userAgent)
  ? undefined
  : window.SpeechRecognition || window.webkitSpeechRecognition

const IS_ANDROID = /Android/i.test(navigator.userAgent)

// The browser may still correct the last words after Stop; don't wait longer than this
const STOP_TIMEOUT_MS = 1500

const HOME_ASSISTANT_APP = homeAssistantApp(navigator.userAgent)

// How to give the page HTTPS, with the names that each of Home Assistant's apps uses in its settings
const APPLE_STEPS = 'choose your server. Under External URL, turn on Home Assistant Cloud (or Link) and save. Then clear the Internal URL, save, and reopen the app.'
const INSECURE_MESSAGE = {
  android: "The microphone only works over HTTPS. In Home Assistant's settings, open Companion app and your server. Under Home Assistant URL, turn on Home Assistant Cloud (or Link), then clear the internal connection URL. Until then, use the microphone key on your keyboard.",
  mac: `The microphone only works over HTTPS. In the Mac's menu bar, open Home Assistant, then Preferences, and ${APPLE_STEPS} Until then, use your Mac's own dictation.`,
  ios: `The microphone only works over HTTPS. In Home Assistant's settings, open Companion app and ${APPLE_STEPS} Until then, use the microphone key on your keyboard.`,
}[HOME_ASSISTANT_APP]
  ?? 'Browsers only allow the microphone over HTTPS. Open Alfred at an HTTPS address, or use the microphone key on your keyboard.'

const BLOCKED_MESSAGE = {
  android: "Microphone access is blocked. Allow it for the Home Assistant app in your phone's settings.",
  mac: 'Microphone access is blocked. In System Settings, open Privacy & Security, then Microphone, and turn on Home Assistant.',
  ios: 'Microphone access is blocked. Allow it for the Home Assistant app in the Settings app of this device.',
}[HOME_ASSISTANT_APP]
  ?? 'Microphone access is blocked. Allow it for this site in your browser settings.'

const NO_ENGINE_MESSAGE =
  'Nothing here can turn speech into text yet. In Home Assistant, open Settings, then Voice assistants, and choose a speech-to-text engine for your assistant. Until then, use the microphone key on your keyboard.'

// Someone may have picked it so that their voice stays at home, so don't switch without saying so
const LOCAL_GONE_MESSAGES = {
  home_assistant: "Local speech recognition is no longer installed. Tap the microphone again to use Home Assistant's instead, which may send your recording to a cloud service.",
  browser: "Local speech recognition is no longer installed. Tap the microphone again to use your browser's instead, which may send your voice to a cloud service.",
}

const ERROR_MESSAGES = {
  'not-allowed': BLOCKED_MESSAGE,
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

const ENGINE_KEY = 'speech_engine' // 'browser', 'local' or 'home_assistant'

export default function useVoice() {
  const [isListening, setIsListening] = useState(false)
  const [transcript, setTranscript] = useState('') // words heard so far, while listening
  const [voiceEnabled, setVoiceEnabled] = useState(false)
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [voiceError, setVoiceError] = useState(null)
  const [isFinishing, setIsFinishing] = useState(false) // stopped, last words still coming
  const [found, setFound] = useState({}) // our own engines
  const [chosenEngine, setChosenEngine] = useState(() => localStorage.getItem(ENGINE_KEY))
  const recognitionRef = useRef(null) // { stop, abort } while listening
  const stopTimerRef = useRef(null)
  const synthRef = useRef(window.speechSynthesis) // web views on Android have none

  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        recognitionRef.current.abort()
      }
      synthRef.current?.cancel()
    }
  }, [])

  useEffect(() => {
    findEngines().then(setFound)
  }, [])

  // In order of preference. Home Assistant's is for where the browser has none
  const engines = [
    SpeechRecognition && 'browser',
    found.local && 'local',
    !SpeechRecognition && found.home_assistant && 'home_assistant',
  ].filter(Boolean)
  const speechEngine = engines.includes(chosenEngine) ? chosenEngine : engines[0]

  const setSpeechEngine = useCallback((engine) => {
    localStorage.setItem(ENGINE_KEY, engine)
    setChosenEngine(engine)
    if (engine === 'local') warmUp()
  }, [])

  const listenByRecording = useCallback(async (engine, onDone) => {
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
      const started = await record({
        engine,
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
    if (recognitionRef.current) return
    // Over plain HTTP (a phone on http://<LAN IP>:8000) recognition fails without explanation
    if (!window.isSecureContext) {
      setVoiceError(INSECURE_MESSAGE)
      return
    }
    if (!speechEngine) {
      setVoiceError(NO_ENGINE_MESSAGE)
      return
    }
    if (chosenEngine === 'local' && found.local === false) {
      setVoiceError(LOCAL_GONE_MESSAGES[speechEngine])
      setSpeechEngine(speechEngine)
      return
    }
    setVoiceError(null)

    synthRef.current?.cancel() // or the microphone picks up the reply being read aloud

    if (speechEngine !== 'browser') {
      listenByRecording(speechEngine, onDone)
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
  }, [speechEngine, chosenEngine, found.local, setSpeechEngine, listenByRecording])

  const clearVoiceError = useCallback(() => setVoiceError(null), [])

  const stopListening = useCallback(() => {
    recognitionRef.current?.stop()
  }, [])

  const speak = useCallback((text) => {
    if (!voiceEnabled || !synthRef.current) return

    synthRef.current?.cancel()
    const utterance = new SpeechSynthesisUtterance(text)
    utterance.rate = 1.05
    utterance.pitch = 1
    utterance.onstart = () => setIsSpeaking(true)
    utterance.onend = () => setIsSpeaking(false)
    utterance.onerror = () => setIsSpeaking(false)
    synthRef.current.speak(utterance)
  }, [voiceEnabled])

  const stopSpeaking = useCallback(() => {
    synthRef.current?.cancel()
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
    // In Home Assistant's app the button is always there, to say what is missing
    hasRecognition: engines.length > 0 || HOME_ASSISTANT_APP !== null,
    speechEngines: engines,
    canReadAloud: !!window.speechSynthesis,
    speechEngine,
    setSpeechEngine,
    setVoiceEnabled,
    startListening,
    stopListening,
    speak,
    stopSpeaking,
  }
}
