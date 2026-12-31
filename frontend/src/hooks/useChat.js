import { useState, useCallback, useEffect, useRef } from 'react'
import { eventsOf, withEvent } from './replyEvents'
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

// Waits before each try to pick up a reply again after the connection broke, such as when a phone wakes up
const REJOIN_MS = [500, 1500, 4000]
const MAX_BREAKS = 10
const CUT_OFF = 'The rest of this reply is gone, most likely because Alfred was restarted. Check whether anything changed, then ask him to go on.'
const BROKEN = 'The connection to Alfred broke, so part of this reply may be missing. Reload the page to see all of it.'

const NEW_REPLY = { role: 'assistant', content: '', isStreaming: true }

const wait = (ms) => new Promise(resolve => setTimeout(resolve, ms))

/** The messages once nothing more is coming, without a reply that never got any content. */
function finished(messages) {
  return messages
    .map(m => m.isStreaming ? { ...m, isStreaming: false } : m)
    .filter(m => m.role === 'user' || m.content || m.actions || m.solutions || m.tests || m.setup)
}

export default function useChat(userId) {
  const SESSION_KEY = `ha-assistant-session-${userId}`
  const DISMISSED_KEY = `ha-assistant-draft-dismissed-${userId}`
  const EDITS_KEY = `alfred-draft-edits-${userId}`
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
  // The reply that is coming in: { id, controller, startedAt, isStopped, sessionId, seen: number of events }
  const runningRef = useRef(null)
  const [canStop, setCanStop] = useState(false)
  const [isStopping, setIsStopping] = useState(false)
  const [hasReturned, setHasReturned] = useState(false) // to a reply that nobody had seen the end of
  // Tracks user edits to the YAML panel — separate from the LLM-proposed version
  const editedYamlRef = useRef(null)
  const savedDraftRef = useRef(null) // the draft as the backend has it: { id, yaml }

  const rememberSession = useCallback((id) => {
    sessionIdRef.current = id
    if (id) localStorage.setItem(SESSION_KEY, id)
    else localStorage.removeItem(SESSION_KEY)
  }, [SESSION_KEY])

  const forgetEdits = useCallback(() => {
    editedYamlRef.current = null
    sessionStorage.removeItem(EDITS_KEY)
  }, [EDITS_KEY])

  const showAutomation = useCallback((automation) => {
    // New proposal from LLM — reset edited YAML to the fresh proposal
    forgetEdits()
    savedDraftRef.current = { id: automation.id, yaml: automation.yaml }
    localStorage.removeItem(DISMISSED_KEY)
    setPendingAutomation(automation)
  }, [DISMISSED_KEY, forgetEdits])

  /** The draft is in Home Assistant now, so there is nothing left to confirm. */
  const closeSaved = useCallback((id) => {
    if (savedDraftRef.current?.id !== id) return
    forgetEdits()
    setPendingAutomation(null)
  }, [forgetEdits])

  const startRequest = useCallback((controller, id = newRequestId()) => {
    abortRef.current = controller
    setCanStop(true)
    setIsStopping(false)
    return runningRef.current = { id, controller, startedAt: Date.now(), isStopped: false, sessionId: null, seen: 0 }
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

  /** Show what comes in. Throws if the connection breaks before the end of the reply. */
  const listen = useCallback(async (resp, running) => {
    let isDone = false
    for await (const data of eventsOf(resp)) {
      if (running.controller.signal.aborted) return
      running.seen += 1
      if (data.session_id) {
        running.sessionId = data.session_id
        rememberSession(data.session_id)
      }
      if (data.pending_action) setPendingAction(data.pending_action)
      if (data.automation) showAutomation(data.automation)
      if (data.saved_draft) closeSaved(data.saved_draft)
      if (data.error) setError(data.error)
      if (data.done) isDone = true
      setMessages(prev => [...prev.slice(0, -1), withEvent(prev.at(-1), data)])
    }
    if (!isDone) throw new Error(BROKEN)
  }, [rememberSession, showAutomation, closeSaved])

  /** Show a reply to its end. The backend goes on with it when the connection breaks, so ask for the rest. */
  const follow = useCallback(async (resp, running) => {
    const { signal } = running.controller
    const url = () => `api/session/${running.sessionId}/reply/${running.id}`

    const rejoin = async () => {
      for (const ms of REJOIN_MS) {
        await wait(ms)
        signal.throwIfAborted()
        const answer = await reach(`${url()}?after=${running.seen}`, { signal }).catch(() => null)
        if (answer?.ok) return answer
        if (answer?.status === 404) throw new Error(CUT_OFF) // it ended with the backend
        if (answer) break
      }
      signal.throwIfAborted()
      throw new Error(BROKEN)
    }

    for (let breaks = 0; ; breaks++) {
      try {
        await listen(resp ?? await rejoin(), running)
        break
      } catch (err) {
        if (signal.aborted || !resp || !running.sessionId || breaks === MAX_BREAKS) throw err
        resp = null
      }
    }
    // From now on the history is enough, and a reload doesn't bring its cards back
    if (!signal.aborted && running.sessionId) reach(url(), { method: 'DELETE' }).catch(() => {})
  }, [listen])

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

  // Restore the previous conversation after a page reload, and go on with a reply that is still coming
  useEffect(() => {
    const id = sessionIdRef.current
    if (!id) return
    const controller = new AbortController()
    abortRef.current = controller
    let running = null

    const restore = async () => {
      try {
        const resp = await reach(`api/session/${id}`, { signal: controller.signal })
        if (sessionIdRef.current !== id) return // reset while loading
        if (resp.status === 404) {
          rememberSession(null)
          return
        }
        if (!resp.ok) throw new Error(`Server error ${resp.status}`)
        const { messages: before, automation, reply } = await resp.json()
        if (sessionIdRef.current !== id) return

        // A draft made while they were away can't be the one they dismissed
        const isNewDraft = reply?.events.some(e => e.automation) && localStorage.getItem(DISMISSED_KEY) !== reply.id
        if (isNewDraft) localStorage.removeItem(DISMISSED_KEY)
        if (automation && !localStorage.getItem(DISMISSED_KEY)) {
          // Edits that weren't sent yet, unless the draft has changed since
          const edits = JSON.parse(sessionStorage.getItem(EDITS_KEY))
          const editedYaml = edits?.id === automation.id && edits.base === automation.yaml ? edits.yaml : null
          editedYamlRef.current = editedYaml
          savedDraftRef.current = { id: automation.id, yaml: automation.yaml }
          setPendingAutomation({ ...automation, editedYaml, isRestored: true })
        }
        if (!reply) {
          setMessages(prev => prev.length ? prev : before)
          return
        }
        running = startRequest(controller, reply.id)
        running.sessionId = id
        running.seen = reply.events.length
        setMessages([...before, reply.events.reduce(withEvent, NEW_REPLY)])
        setPendingAction(reply.events.findLast(e => e.pending_action)?.pending_action ?? null)
        setError(reply.events.findLast(e => e.error)?.error ?? null)
        setHasReturned(true)
        setIsLoading(false)
        setIsStreaming(true)
        await follow(await reach(`api/session/${id}/reply/${reply.id}?after=${running.seen}`, { signal: controller.signal }), running)
      } catch (err) {
        // Keep the id: the backend may only be restarting
        if (err.name !== 'AbortError') console.warn('Could not restore the conversation:', err)
        if (err.name !== 'AbortError' && running) setError(err.message)
      } finally {
        if (!controller.signal.aborted) {
          setIsLoading(false)
          setIsStreaming(false)
          if (running) setMessages(finished)
        }
        if (running) endRequest(running)
        if (abortRef.current === controller) abortRef.current = null
      }
    }
    restore()
    return () => controller.abort()
  }, [rememberSession, startRequest, endRequest, follow, DISMISSED_KEY, EDITS_KEY])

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

      if (body.edited_yaml && savedDraftRef.current) savedDraftRef.current.yaml = body.edited_yaml
      setMessages(prev => [...prev, NEW_REPLY])
      setIsLoading(false)
      setIsStreaming(true)
      await follow(resp, running)
    } catch (err) {
      if (err.name !== 'AbortError') {
        setError(err.message)
      }
    } finally {
      if (abortRef.current === controller) setMessages(finished) // also when the connection broke
      setIsLoading(false)
      setIsStreaming(false)
      setIsConfirming(false)
      if (abortRef.current === controller) abortRef.current = null
      endRequest(running)
    }
  }, [follow, startRequest, endRequest])

  // Called by AutomationPanel when user edits the YAML textarea
  const updateEditedYaml = useCallback((yaml) => {
    editedYamlRef.current = yaml
    const { id, yaml: base } = savedDraftRef.current
    sessionStorage.setItem(EDITS_KEY, JSON.stringify({ id, base, yaml }))
  }, [EDITS_KEY])

  const loadExistingForEdit = useCallback(async ({ id, kind }) => {
    // Stop any stream still running so it can't write into the new session's state.
    abandon()
    abortRef.current?.abort()
    const previousSessionId = sessionIdRef.current
    setError(null)
    setIsLoading(true)
    setIsStreaming(false)

    setMessages([NEW_REPLY])
    setPendingAction(null)
    setPendingAutomation(null)
    rememberSession(null)
    forgetEdits()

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

      setIsLoading(false)
      setIsStreaming(true)
      await follow(resp, running)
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
  }, [rememberSession, forgetEdits, follow, startRequest, endRequest, abandon])

  /**
   * Picks one of the options after a diagnosis, by its place in the list. One with a draft opens in the
   * YAML panel, where nothing is written until Confirm; any other is sent as a message.
   */
  const pickSolution = useCallback(async (solutionsId, picked, { opens, says }) => {
    // Kept with the message, because the home screen shows it too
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
    forgetEdits()
    localStorage.setItem(DISMISSED_KEY, runningRef.current?.id ?? '1')
  }, [DISMISSED_KEY, forgetEdits])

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
    forgetEdits()
  }, [rememberSession, forgetEdits, abandon])

  return {
    messages,
    isLoading,
    isStreaming,
    isConfirming,
    canStop,
    isStopping,
    hasReturned,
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
