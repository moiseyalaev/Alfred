import { useState, useRef, useEffect } from 'react'
import { Send, Mic, Square } from 'lucide-react'
import SlashPicker from './SlashPicker'
import ConfirmModal from './ConfirmModal'
import useEditableList from '../hooks/useEditableList'
import { appendSpoken } from '../hooks/transcript'
import useMediaQuery, { TOUCH_QUERY } from '../hooks/useMediaQuery'
import styles from './ChatInput.module.css'

const SPEECH_ENGINES = [
  { id: 'browser', label: 'Browser', title: "Your browser's speech recognition" },
  { id: 'local', label: 'Local', title: 'Runs on the computer that hosts this app and knows your device names' },
]

export default function ChatInput({
  text,
  setText,
  onSend,
  onLoadForEdit,
  disabled,
  isDeploying,
  isListening,
  isFinishing,
  transcript,
  onStartListening,
  onStopListening,
  hasRecognition,
  canChooseEngine,
  speechEngine,
  onChooseEngine,
  voiceError,
  onClearVoiceError,
  isCompact, // on the home screen: without the hints below
}) {
  const [pendingItem, setPendingItem] = useState(null)
  const inputRef = useRef(null)
  const wrapperRef = useRef(null)
  const canEdit = !!onLoadForEdit // only admins
  const editable = useEditableList(canEdit)
  const isTouch = useMediaQuery(TOUCH_QUERY)

  useEffect(() => {
    // On touch devices focusing opens the keyboard over the reply, so wait for a tap
    if (!disabled && !isTouch) inputRef.current?.focus()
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

  const showPicker = canEdit && text.startsWith('/') && !pendingItem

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
    if (showPicker || pendingItem) return
    onSend(trimmed)
    setText('')
  }

  const handleKeyDown = (e) => {
    // The confirm modal owns Enter/Escape; don't also send the "/edit ..." text as chat.
    if (pendingItem) {
      e.preventDefault()
      return
    }
    // Enter ends dictation; a second Enter sends, after a chance to edit
    if (isListening) {
      if (e.key === 'Enter') {
        e.preventDefault()
        onStopListening()
      }
      return
    }
    if (showPicker) {
      if (['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(e.key)) return
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSubmit(e)
    }
  }

  const handlePick = (item) => {
    setPendingItem(item)
  }

  const handleClosePicker = () => {
    setText('')
  }

  const handleConfirmEdit = async () => {
    const item = pendingItem
    setPendingItem(null)
    setText('')
    await onLoadForEdit({ id: item.id, kind: item.kind })
  }

  const handleCancelEdit = () => {
    setPendingItem(null)
  }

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
            />
          )}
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
            placeholder={
              isListening ? 'Listening...'
              : isDeploying ? 'Deploying to Home Assistant — please wait…'
              : disabled ? 'Waiting for response…'
              : !canEdit ? 'Control a device or ask about the home…'
              : isTouch ? 'Control a device or describe an automation…'
              : 'Control a device, describe an automation, or type / to edit one…'
            }
            disabled={disabled}
            rows={1}
          />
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
            <button
              type="submit"
              className={`${styles.btn} ${styles.sendBtn}`}
              disabled={!text.trim() || disabled || showPicker || isListening}
            >
              <Send size={14} />
            </button>
          </div>
        </div>
        {voiceError && <p className={styles.voiceError} role="alert">{voiceError}</p>}
        {(!isCompact || isListening || isFinishing) && <p className={styles.hint}>
          {isFinishing ? 'Working out the last words…'
            : isListening ? 'Tap stop when you are done. You can edit before sending.'
            : isDeploying ? 'Writing to Home Assistant and reloading…'
            : !canEdit ? (isTouch ? '' : 'Press Enter to send · Shift+Enter for new line')
            : isTouch ? 'Type / to edit an existing automation, script or scene'
            : 'Press Enter to send · Shift+Enter for new line · / to edit existing'}
        </p>}
        {canChooseEngine && !isCompact && (
          <div className={styles.engines} role="radiogroup" aria-label="Speech recognition">
            <span>Speech:</span>
            {SPEECH_ENGINES.map(({ id, label, title }) => (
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

      <ConfirmModal
        open={!!pendingItem}
        title={pendingItem ? `Start editing '${pendingItem.name}'?` : ''}
        body="Your current chat will be cleared. This cannot be undone."
        confirmLabel="Start editing"
        cancelLabel="Cancel"
        onConfirm={handleConfirmEdit}
        onCancel={handleCancelEdit}
      />
    </>
  )
}
