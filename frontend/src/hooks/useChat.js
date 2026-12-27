import { useState, useCallback, useEffect, useRef } from 'react'
import { reach, sendJson } from './request'

// The backend stores the conversation; the browser only remembers which one it was
// and whether its draft was dismissed, for each person who uses this browser.
const OLD_SESSION_KEY = 'ha-assistant-session' // from before there were accounts

function startingSession(key) {
  const old = localStorage.getItem(OLD_SESSION_KEY)
  localStorage.removeItem(OLD_SESSION_KEY)
  if (old && !localStorage.getItem(key)) localStorage.setItem(key, old)
  return localStorage.getItem(key)
}

// Long enough for a slow phone connection. A stopped reply itself may take longer to end.
const STOP_TIMEOUT_MS = 8000
// Stop appears where Send was, so the second half of a double tap lands on it
const DOUBLE_TAP_MS = 400

/** A name for one request, by which it can be stopped. randomUUID() is missing over plain HTTP. */
function newRequestId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('')
}

/** The messages once nothing more is coming, without a reply that never got any content. */
function finished(messages) {
  return messages
    .map(m => m.isStreaming ? { ...m, isStreaming: false } : m)
    .filter(m => m.role === 'user' || m.content || m.actions || m.solutions || m.tests || m.setup)
}

export default function useChat(userId) {
  const SESSION_KEY = `ha-assistant-session-${userId}`
  const DISMISSED_KEY = `ha-assistant-draft-dismissed-${userId}`
  const [messages, setMessages] = useState([])
  const [isLoading, setIsLoading] = useState(() => !!startingSession(SESSION_KEY))
  const [isStreaming, setIsStreaming] = useState(false)
  const [pendingAutomation, setPendingAutomation] = useState(null)
  const [isConfirming, setIsConfirming] = useState(false)
  // Device action waiting for a yes: { id, actions: [text] }
  const [pendingAction, setPendingAction] = useState(null)
  const [error, setError] = useState(null)
  const sessionIdRef = useRef(localStorage.getItem(SESSION_KEY))
  const abortRef = useRef(null)
  // The reply that Stop would end: { id, controller, startedAt, isStopped }
  const runningRef = useRef(null)
  const [canStop, setCanStop] = useState(false)
  const [isStopping, setIsStopping] = useState(false)
  // Tracks user edits to the YAML panel — separate from the LLM-proposed version
  const editedYamlRef = useRef(null)

  const rememberSession = useCallback((id) => {
    sessionIdRef.current = id
    if (id) localStorage.setItem(SESSION_KEY, id)
    else localStorage.removeItem(SESSION_KEY)
  }, [SESSION_KEY])

  const showAutomation = useCallback((automation) => {
    // New proposal from LLM — reset edited YAML to the fresh proposal
    editedYamlRef.current = null
    localStorage.removeItem(DISMISSED_KEY)
    setPendingAutomation(automation)
  }, [DISMISSED_KEY])

  // Restore the previous conversation after a page reload
  useEffect(() => {
    const id = sessionIdRef.current
    if (!id) return
    const controller = new AbortController()
    abortRef.current = controller

    const restore = async () => {
      try {
        const resp = await reach(`api/session/${id}`, { signal: controller.signal })
        if (sessionIdRef.current !== id) return // reset while loading
        if (resp.status === 404) {
          rememberSession(null)
          return
        }
        if (!resp.ok) throw new Error(`Server error ${resp.status}`)
        const data = await resp.json()
        if (sessionIdRef.current !== id) return
        setMessages(prev => prev.length ? prev : data.messages)
        if (data.automation && !localStorage.getItem(DISMISSED_KEY)) {
          setPendingAutomation({ ...data.automation, isRestored: true })
        }
      } catch (err) {
        // Keep the id: the backend may only be restarting
        if (err.name !== 'AbortError') console.warn('Could not restore the conversation:', err)
      } finally {
        if (!controller.signal.aborted) setIsLoading(false)
        if (abortRef.current === controller) abortRef.current = null
      }
    }
    restore()
    return () => controller.abort()
  }, [rememberSession, DISMISSED_KEY])

  const startRequest = useCallback((controller) => {
    abortRef.current = controller
    setCanStop(true)
    setIsStopping(false)
    return runningRef.current = { id: newRequestId(), controller, startedAt: Date.now(), isStopped: false }
  }, [])

  /** After the last event. A later request may already have taken over. */
  const endRequest = useCallback((running) => {
    if (runningRef.current !== running) return
    runningRef.current = null
    setCanStop(false)
    setIsStopping(false)
    if (!running.isStopped) return
    setPendingAction(null) // the backend dropped it too
    setMessages(prev => prev.at(-1)?.role === 'assistant' ? [...prev.slice(0, -1), { ...prev.at(-1), isStopped: true }] : prev)
  }, [])

  // The backend ends the reply and says in it what had already happened, so keep listening
  const stop = useCallback(async () => {
    const running = runningRef.current
    if (!running || Date.now() - running.startedAt < DOUBLE_TAP_MS) return
    running.isStopped = true
    setIsStopping(true)
    try {
      const { stopped } = await sendJson('POST', 'api/chat/stop', { request_id: running.id }, AbortSignal.timeout(STOP_TIMEOUT_MS))
      if (stopped || runningRef.current !== running) return
      running.isStopped = false
      setIsStopping(false)
    } catch {
      if (runningRef.current !== running) return
      running.controller.abort()
      setError("Alfred didn't answer, so he may still be working on it. Check your devices before you ask again.")
    }
  }, [])

  /** Stop a reply that nobody will see any more, because its chat is being cleared. */
  const abandon = useCallback(() => {
    const running = runningRef.current
    if (!running) return
    // Closing the connection isn't enough: something in between may keep it open
    sendJson('POST', 'api/chat/stop', { request_id: running.id }).catch(() => {})
    running.controller.abort()
  }, [])

  const send = useCallback(async (message, confirmed = false, actionDecision = null) => {
    setError(null)
    setPendingAction(null) // the backend drops it on any new message
    if (confirmed) setIsConfirming(true)

    if (message) {
      setMessages(prev => [...prev, { role: 'user', content: message }])
    }

    setIsLoading(true)
    setIsStreaming(false)

    const body = { message: message || '', confirmed }
    if (actionDecision) body.action_decision = actionDecision
    if (sessionIdRef.current) body.session_id = sessionIdRef.current
    // Always send the current edited YAML so the backend (and therefore Claude)
    // works from the user's latest version, not the original LLM proposal
    if (editedYamlRef.current !== null) body.edited_yaml = editedYamlRef.current

    const controller = new AbortController()
    const running = startRequest(controller)
    body.request_id = running.id

    try {
      const resp = await reach('api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: controller.signal,
      })

      if (!resp.ok) {
        const text = await resp.text()
        throw new Error(`Server error ${resp.status}: ${text}`)
      }

      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let assistantText = ''
      let buffer = ''

      setMessages(prev => [...prev, { role: 'assistant', content: '', isStreaming: true }])
      setIsLoading(false)
      setIsStreaming(true)

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop()

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          try {
            const data = JSON.parse(line.slice(6))

            if (data.session_id) rememberSession(data.session_id)

            if (data.text) {
              assistantText += data.text
              setMessages(prev => {
                const updated = [...prev]
                updated[updated.length - 1] = {
                  ...updated[updated.length - 1],
                  role: 'assistant',
                  content: assistantText,
                  isStreaming: true,
                  working: null,
                }
                return updated
              })
            }

            if (data.working) {
              setMessages(prev => [...prev.slice(0, -1), { ...prev[prev.length - 1], working: data.working }])
            }

            if (data.device_action) {
              setMessages(prev => {
                const last = prev[prev.length - 1]
                const actions = [...(last.actions || []), data.device_action]
                return [...prev.slice(0, -1), { ...last, actions }]
              })
            }

            if (data.pending_action) setPendingAction(data.pending_action)

            if (data.automation) {
              showAutomation(data.automation)
            }

            if (data.solutions) {
              setMessages(prev => {
                const updated = [...prev]
                updated[updated.length - 1] = { ...updated[updated.length - 1], solutions: data.solutions }
                return updated
              })
            }

            if (data.setup) {
              setMessages(prev => [...prev.slice(0, -1), { ...prev[prev.length - 1], setup: data.setup }])
            }

            if (data.tests) {
              setMessages(prev => {
                const last = prev[prev.length - 1]
                return [...prev.slice(0, -1), { ...last, tests: [...(last.tests || []), data.tests] }]
              })
            }

            if (data.done) {
              setMessages(prev => {
                const updated = [...prev]
                updated[updated.length - 1] = { ...updated[updated.length - 1], isStreaming: false }
                return updated
              })
            }
          } catch {
            // skip malformed
          }
        }
      }

    } catch (err) {
      if (err.name !== 'AbortError') {
        setError(err.message)
        setMessages(prev => {
          if (prev.length > 0 && prev[prev.length - 1].role === 'assistant' && !prev[prev.length - 1].content) {
            return prev.slice(0, -1)
          }
          return prev
        })
      }
    } finally {
      if (abortRef.current === controller) setMessages(finished) // also when the connection broke
      setIsLoading(false)
      setIsStreaming(false)
      setIsConfirming(false)
      if (abortRef.current === controller) abortRef.current = null
      endRequest(running)
    }
  }, [rememberSession, showAutomation, startRequest, endRequest])

  // Called by AutomationPanel when user edits the YAML textarea
  const updateEditedYaml = useCallback((yaml) => {
    editedYamlRef.current = yaml
  }, [])

  const loadExistingForEdit = useCallback(async ({ id, kind }) => {
    // Stop any stream still running so it can't write into the new session's state.
    abandon()
    abortRef.current?.abort()
    const previousSessionId = sessionIdRef.current
    setError(null)
    setIsLoading(true)
    setIsStreaming(false)

    setMessages([{ role: 'assistant', content: '', isStreaming: true }])
    setPendingAction(null)
    setPendingAutomation(null)
    rememberSession(null)
    editedYamlRef.current = null

    const controller = new AbortController()
    const running = startRequest(controller)

    try {
      const resp = await reach('api/load-for-edit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id, kind, session_id: previousSessionId, request_id: running.id }),
        signal: controller.signal,
      })

      if (!resp.ok) {
        const text = await resp.text()
        throw new Error(`Server error ${resp.status}: ${text}`)
      }

      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let assistantText = ''
      let buffer = ''
      let assistantPushed = false

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop()

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          try {
            const data = JSON.parse(line.slice(6))
            if (data.session_id) rememberSession(data.session_id)
            if (data.automation) {
              showAutomation(data.automation)
            }
            if (data.text) {
              assistantText += data.text
              if (!assistantPushed) {
                setMessages([{ role: 'assistant', content: assistantText, isStreaming: true }])
                assistantPushed = true
                setIsLoading(false)
                setIsStreaming(true)
              } else {
                setMessages([{ role: 'assistant', content: assistantText, isStreaming: true }])
              }
            }
            if (data.working) {
              setMessages([{ role: 'assistant', content: assistantText, isStreaming: true, working: data.working }])
            }
            if (data.done) {
              setMessages(prev => prev.length
                ? [{ ...prev[0], isStreaming: false }]
                : prev
              )
            }
          } catch {
            // skip malformed
          }
        }
      }
    } catch (err) {
      if (err.name !== 'AbortError') {
        setError(err.message)
      }
    } finally {
      if (abortRef.current === controller) setMessages(finished)
      setIsLoading(false)
      setIsStreaming(false)
      if (abortRef.current === controller) abortRef.current = null
      endRequest(running)
    }
  }, [rememberSession, showAutomation, startRequest, endRequest, abandon])

  /**
   * Picks one of the options after a diagnosis, by its place in the list. One with a draft opens in the
   * YAML panel, where nothing is written until Confirm; any other is sent as a message.
   */
  const pickSolution = useCallback(async (solutionsId, picked, { opens, says }) => {
    // Kept with the message, because opening the YAML panel builds the chat anew
    const markPicked = () => setMessages(prev => prev.map(m => (
      m.solutions?.id === solutionsId ? { ...m, solutions: { ...m.solutions, picked } } : m)))
    if (!opens) {
      markPicked()
      send(says)
      return
    }
    setError(null)
    try {
      const resp = await reach('api/solutions/choose', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: sessionIdRef.current, solutions_id: solutionsId, number: opens }),
      })
      const data = await resp.json()
      if (!resp.ok) throw new Error(data.error || `Server error ${resp.status}`)
      markPicked()
      showAutomation(data.automation)
    } catch (err) {
      setError(err.message)
    }
  }, [showAutomation, send])

  const confirm = useCallback(() => {
    send('', true)
  }, [send])

  const answerAction = useCallback((approve) => {
    if (!pendingAction) return
    send(approve ? 'Yes, do it' : 'No, cancel', false, { id: pendingAction.id, approve })
  }, [pendingAction, send])

  const dismissAutomation = useCallback(() => {
    setPendingAutomation(null)
    editedYamlRef.current = null
    localStorage.setItem(DISMISSED_KEY, '1')
  }, [DISMISSED_KEY])

  const reset = useCallback(() => {
    abandon()
    setMessages([])
    setPendingAction(null)
    setPendingAutomation(null)
    setIsConfirming(false)
    setError(null)
    if (sessionIdRef.current) {
      fetch(`api/session/${sessionIdRef.current}`, { method: 'DELETE' }).catch(() => {})
    }
    rememberSession(null)
    editedYamlRef.current = null
  }, [rememberSession, abandon])

  return {
    messages,
    isLoading,
    isStreaming,
    isConfirming,
    canStop,
    isStopping,
    pendingAutomation,
    pendingAction,
    error,
    send,
    stop,
    confirm,
    answerAction,
    pickSolution,
    dismissAutomation,
    updateEditedYaml,
    reset,
    loadExistingForEdit,
  }
}
