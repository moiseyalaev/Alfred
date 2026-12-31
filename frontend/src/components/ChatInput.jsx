import { useRef, useEffect, useState } from 'react'
import { Send, Mic, Square } from 'lucide-react'
import CopyButton from './CopyButton'
import SlashPicker from './SlashPicker'
import useEditableList from '../hooks/useEditableList'
import { appendSpoken } from '../hooks/transcript'
import { hasModifier, isWriting, sendsMessage } from '../hooks/textKeys'
import useMediaQuery, { TOUCH_QUERY } from '../hooks/useMediaQuery'
import styles from './ChatInput.module.css'

const SPEECH_ENGINES = [
  { id: 'home_assistant', label: 'Home Assistant', title: "The speech-to-text of Home Assistant's voice assistant" },
  { id: 'browser', label: 'Browser', title: "Your browser's speech recognition" },
  { id: 'local', label: 'Local', title: 'Runs on the computer that hosts this app and knows your device names' },
]

export default function ChatInput({
  text,
  setText,
  onSend,
  onLoadForEdit,
  onStop, // null when there is nothing to stop
  isStopping,
  disabled, // while Alfred is answering
  isDeploying,
  isListening,
  isFinishing,
  transcript,
  onStartListening,
  onStopListening,
  hasRecognition,
  speechEngines, // the ones that work here
  speechEngine,
  onChooseEngine,
  voiceError,
  onClearVoiceError,
  placeholder, // instead of the usual one
  isCompact, // on the home screen: without the hints below
}) {
  const inputRef = useRef(null)
  const wrapperRef = useRef(null)
  const canEdit = !!onLoadForEdit // only admins
  const editable = useEditableList(canEdit)
  const isTouch = useMediaQuery(TOUCH_QUERY)

  useEffect(() => {
    // On touch devices focusing opens the keyboard over the reply, so wait for a tap
    // Don't take it from someone who is writing elsewhere, such as in the draft
    if (!disabled && !isTouch && !isWriting()) inputRef.current?.focus()
  }, [disabled, isTouch])

  // While listening, show the words after anything already typed
  const shownText = isListening ? appendSpoken(text, transcript) : text

  useEffect(() => {
    if (isListening && inputRef.current) inputRef.current.scrollTop = inputRef.current.scrollHeight
  }, [isListening, shownText])

  const startListening = () => {
    onStartListening((spoken) => {
      setText(prev => appendSpoken(prev, spoken))
      // Same as above: on touch devices the keyboard opens when they tap to edit
      if (!isTouch) inputRef.current?.focus()
    })
  }

  const [isPickerClosed, setIsPickerClosed] = useState(false) // until the next message that starts with /
  if (isPickerClosed && !text.startsWith('/')) setIsPickerClosed(false)
  const showPicker = canEdit && text.startsWith('/') && !isPickerClosed

  useEffect(() => {
    if (showPicker) editable.refresh()
    // editable.refresh is stable (useCallback with []), safe to omit
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showPicker])

  const filterQuery = (() => {
    if (!text.startsWith('/')) return ''
    const m = text.match(/^\/(edit)?\s*(.*)$/i)
    return m ? (m[2] || '') : ''
  })()

  const handleSubmit = (e) => {
    e?.preventDefault()
    const trimmed = text.trim()
    if (!trimmed || disabled || isListening) return
    if (showPicker) return
    onSend(trimmed)
    setText('')
  }

  const handleKeyDown = (e) => {
    // Enter ends dictation; a second Enter sends, after a chance to edit
    if (isListening) {
      if (e.key === 'Enter') {
        e.preventDefault()
        onStopListening()
      }
      return
    }
    if (showPicker) {
      if (!hasModifier(e) && ['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(e.key)) return
    }
    if (sendsMessage(e.nativeEvent)) {
      e.preventDefault()
      handleSubmit(e)
    }
  }

  const handlePick = (item) => {
    setText('')
    inputRef.current?.blur() // the question that follows owns Enter and Escape
    onLoadForEdit(item)
  }

  const handleClosePicker = () => setIsPickerClosed(true) // what they wrote stays

  const hint =
    isListening ? 'Listening...'
    : isStopping ? 'Stopping…'
    : isDeploying ? 'Deploying to Home Assistant — please wait…'
    : disabled ? 'Waiting for response…'
    : placeholder ? placeholder
    : !canEdit ? 'Control a device or ask about the home…'
    : isTouch ? 'Control a device or describe an automation…'
    : 'Control a device, describe an automation, or type / to edit one…'

  return (
    <>
      <form className={styles.form} onSubmit={handleSubmit}>
        <div className={styles.inputWrapper} ref={wrapperRef}>
          {showPicker && (
            <SlashPicker
              items={editable.items}
              query={filterQuery}
              onPick={handlePick}
              onClose={handleClosePicker}
              inputRef={inputRef}
            />
          )}
          <div className={styles.grow} data-text={shownText || hint}>
            <textarea
              ref={inputRef}
              className={`${styles.input} ${isListening ? styles.interim : ''}`}
              value={shownText}
              readOnly={isListening}
              onChange={(e) => {
                setText(e.target.value)
                onClearVoiceError()
              }}
              onKeyDown={handleKeyDown}
              placeholder={hint}
              disabled={disabled}
              rows={1}
            />
          </div>
          <div className={styles.buttons}>
            {hasRecognition && (
              <button
                type="button"
                className={`${styles.btn} ${isListening ? styles.listening : ''}`}
                onClick={isListening ? onStopListening : startListening}
                disabled={isFinishing}
                title={isListening ? 'Stop listening' : 'Voice input'}
              >
                {isListening ? <Square size={14} /> : <Mic size={14} />}
              </button>
            )}
            {disabled && onStop ? (
              <button
                type="button"
                className={`${styles.btn} ${styles.stopBtn}`}
                onClick={onStop}
                disabled={isStopping}
                aria-label="Stop Alfred"
                title="Stop"
              >
                <Square size={14} fill="currentColor" />
              </button>
            ) : (
              <button
                type="submit"
                className={`${styles.btn} ${styles.sendBtn}`}
                disabled={!text.trim() || disabled || showPicker || isListening}
                aria-label="Send"
              >
                <Send size={14} />
              </button>
            )}
          </div>
        </div>
        {voiceError && <p className={styles.voiceError} role="alert"><span>{voiceError}</span> <CopyButton text={voiceError} /></p>}
        {(!isCompact || isListening || isFinishing) && <p className={styles.hint}>
          {isFinishing ? 'Working out the last words…'
            : isListening ? 'Tap stop when you are done. You can edit before sending.'
            : isStopping ? 'A change that has already begun is finished first'
            : isDeploying ? 'Writing to Home Assistant and reloading…'
            : !canEdit ? (isTouch ? '' : 'Press Enter to send · Shift+Enter for new line')
            : isTouch ? 'Type / to edit an existing automation, script or scene'
            : 'Press Enter to send · Shift+Enter for new line · / to edit existing'}
        </p>}
        {speechEngines.length > 1 && !isCompact && (
          <div className={styles.engines} role="radiogroup" aria-label="Speech recognition">
            <span>Speech:</span>
            {SPEECH_ENGINES.filter(({ id }) => speechEngines.includes(id)).map(({ id, label, title }) => (
              <button
                key={id}
                type="button"
                role="radio"
                aria-checked={speechEngine === id}
                className={`${styles.engine} ${speechEngine === id ? styles.engineActive : ''}`}
                onClick={() => onChooseEngine(id)}
                disabled={isListening}
                title={title}
              >
                {label}
              </button>
            ))}
          </div>
        )}
      </form>

    </>
  )
}
