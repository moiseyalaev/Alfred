import { useState, useRef, useEffect } from 'react'
import { Send, Mic, Square } from 'lucide-react'
import SlashPicker from './SlashPicker'
import ConfirmModal from './ConfirmModal'
import useEditableList from '../hooks/useEditableList'
import useMediaQuery, { TOUCH_QUERY } from '../hooks/useMediaQuery'
import styles from './ChatInput.module.css'

export default function ChatInput({
  onSend,
  onLoadForEdit,
  disabled,
  isDeploying,
  isListening,
  onStartListening,
  onStopListening,
  hasRecognition,
  voiceError,
  onClearVoiceError,
}) {
  const [text, setText] = useState('')
  const [pendingItem, setPendingItem] = useState(null)
  const inputRef = useRef(null)
  const wrapperRef = useRef(null)
  const editable = useEditableList()
  const isTouch = useMediaQuery(TOUCH_QUERY)

  useEffect(() => {
    // On touch devices focusing opens the keyboard over the reply, so wait for a tap
    if (!disabled && !isTouch) inputRef.current?.focus()
  }, [disabled, isTouch])

  const showPicker = text.startsWith('/') && !pendingItem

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
    if (!trimmed || disabled) return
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
            className={styles.input}
            value={text}
            onChange={(e) => {
              setText(e.target.value)
              onClearVoiceError()
            }}
            onKeyDown={handleKeyDown}
            placeholder={
              isListening ? 'Listening...'
              : isDeploying ? 'Deploying to Home Assistant — please wait…'
              : disabled ? 'Waiting for response…'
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
                onClick={isListening ? onStopListening : onStartListening}
                title={isListening ? 'Stop listening' : 'Voice input'}
              >
                {isListening ? <Square size={14} /> : <Mic size={14} />}
              </button>
            )}
            <button
              type="submit"
              className={`${styles.btn} ${styles.sendBtn}`}
              disabled={!text.trim() || disabled || showPicker}
            >
              <Send size={14} />
            </button>
          </div>
        </div>
        {voiceError && <p className={styles.voiceError} role="alert">{voiceError}</p>}
        <p className={styles.hint}>
          {isDeploying ? 'Writing to Home Assistant and reloading…'
            : isTouch ? 'Type / to edit an existing automation or script'
            : 'Press Enter to send · Shift+Enter for new line · / to edit existing'}
        </p>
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
