import { useRef, useEffect, useCallback, useState } from 'react'
import useChat from './hooks/useChat'
import useVoice from './hooks/useVoice'
import useMediaQuery, { PHONE_QUERY } from './hooks/useMediaQuery'
import useStatus from './hooks/useStatus'
import idForChat from './hooks/idForChat'
import useFollowEnd from './hooks/useFollowEnd'
import useHome from './hooks/useHome'
import useHomeMap from './hooks/useHomeMap'
import useLastPlace from './hooks/useLastPlace'
import useWorkshop from './hooks/useWorkshop'
import { summarize } from './hooks/deviceControls'
import AlfredMenu from './components/AlfredMenu'
import Header from './components/Header'
import EmptyState from './components/EmptyState'
import ChatMessage from './components/ChatMessage'
import ActionConfirm from './components/ActionConfirm'
import DeployBanner from './components/DeployBanner'
import StatusBanner from './components/StatusBanner'
import UpdateBanner from './components/UpdateBanner'
import AutomationPanel from './components/AutomationPanel'
import HistoryPanel from './components/HistoryPanel'
import SpendingPanel from './components/SpendingPanel'
import ProfilePanel from './components/ProfilePanel'
import ChatInput from './components/ChatInput'
import CopyButton from './components/CopyButton'
import ConfirmModal from './components/ConfirmModal'
import HomeView from './components/HomeView'
import PhoneHome from './components/PhoneHome'
import WorkshopView from './components/WorkshopView'
import Navigation from './components/Navigation'
import styles from './App.module.css'

// Split direction: 'horizontal' = chat|panel, 'vertical' = chat/panel
const DEFAULT_RATIO = 55   // percent for the chat pane
const MIN_RATIO = 25
const MAX_RATIO = 80

const WAITING_REPLY = { role: 'assistant', content: '', isStreaming: true }

/** The app itself, for someone who is signed in. */
export default function App({ user, onUserChange, onSignOut }) {
  const isAdmin = user.role === 'admin'
  const chat = useChat(user.id)
  const [scrollRef, jumpToEnd] = useFollowEnd(chat)
  const [lastPlace, rememberPlace] = useLastPlace(user.id, isAdmin)

  const { version, registryAvailable, isOutdated } = useStatus()

  // Split-pane state
  const [splitDir, setSplitDir] = useState('horizontal')
  const [splitRatio, setSplitRatio] = useState(DEFAULT_RATIO)
  const splitContainerRef = useRef(null)
  const dragging = useRef(false)

  // Phones are too narrow for a split, so chat and YAML become tabs there.
  // Both stay mounted, which keeps local YAML edits when switching.
  const isPhone = useMediaQuery(PHONE_QUERY)
  const [phoneTab, setPhoneTab] = useState('chat')
  const [shownAutomation, setShownAutomation] = useState(null)
  const [view, setView] = useState(lastPlace.view)
  const [homeVisit, setHomeVisit] = useState(0)
  const [isTalking, setIsTalking] = useState(false) // on the home screen, showing the reply there
  const [hasReturned, setHasReturned] = useState(false)
  if (chat.hasReturned !== hasReturned) {
    setHasReturned(chat.hasReturned)
    setIsTalking(view === 'home') // or nothing there would show that Alfred is still at it
  }
  const [text, setText] = useState('') // in the message box, which every screen has
  if (chat.pendingAutomation !== shownAutomation) {
    setShownAutomation(chat.pendingAutomation)
    if (chat.pendingAutomation?.isRestored && chat.pendingAutomation.id === lastPlace.draftId) {
      setPhoneTab(lastPlace.phoneTab) // they had seen it, so stay where they were
    } else {
      // A new draft arrived (or was dismissed): bring the relevant tab forward
      setPhoneTab(chat.pendingAutomation ? 'yaml' : 'chat')
      if (chat.pendingAutomation) setView('chat') // drafts are edited and saved there
    }
  }

  const [showHistory, setShowHistory] = useState(false)
  const closeHistory = useCallback(() => setShowHistory(false), [])
  const [showSpending, setShowSpending] = useState(false)
  const closeSpending = useCallback(() => setShowSpending(false), [])

  const [showProfile, setShowProfile] = useState(false)
  const closeProfile = useCallback(() => setShowProfile(false), [])

  const voice = useVoice()

  const home = useHome({ isShown: view === 'home', isAdmin })
  const homeMap = useHomeMap({ isAdmin, isShown: view === 'home', rooms: home.rooms })
  const { refresh } = home
  useEffect(() => {
    if (!chat.isStreaming) refresh() // the reply may have changed something
  }, [chat.isStreaming, refresh])

  const [workshopTab, setWorkshopTab] = useState(lastPlace.workshopTab)
  const [workshopItem, setWorkshopItem] = useState(lastPlace.workshopItem)
  const workshop = useWorkshop({ isShown: view === 'workshop', isAllowed: isAdmin })
  const [editing, setEditing] = useState(null) // what someone picked to edit, until they confirm

  const draftId = shownAutomation?.id
  useEffect(() => {
    // Until the conversation is back, the draft and its tab are still the remembered ones
    const draft = draftId ? { draftId, phoneTab } : chat.isLoading ? { draftId: lastPlace.draftId, phoneTab: lastPlace.phoneTab } : {}
    rememberPlace({ view, workshopTab, workshopItem, ...draft })
  }, [view, workshopTab, workshopItem, draftId, phoneTab, chat.isLoading, lastPlace, rememberPlace])

  const openChat = useCallback(() => {
    setView('chat')
    setIsTalking(false)
  }, [])

  // A hidden pane can't scroll, so catch up when the chat tab is shown again
  useEffect(() => {
    if (isPhone && phoneTab === 'chat') jumpToEnd()
  }, [isPhone, phoneTab, view, jumpToEnd])

  // Speak the last assistant message once streaming completes
  useEffect(() => {
    if (!voice.voiceEnabled || chat.isStreaming) return
    const last = chat.messages[chat.messages.length - 1]
    if (last?.role === 'assistant' && last.content && !last.isStopped) {
      voice.speak(last.content)
    }
  }, [chat.isStreaming, voice.voiceEnabled])

  // Draggable divider — pointer events on document for smooth tracking
  const startDrag = useCallback((e) => {
    e.preventDefault()
    dragging.current = true

    const onMove = (e) => {
      if (!dragging.current || !splitContainerRef.current) return
      const rect = splitContainerRef.current.getBoundingClientRect()
      let ratio
      if (splitDir === 'horizontal') {
        ratio = ((e.clientX - rect.left) / rect.width) * 100
      } else {
        ratio = ((e.clientY - rect.top) / rect.height) * 100
      }
      setSplitRatio(Math.min(Math.max(ratio, MIN_RATIO), MAX_RATIO))
    }

    const onUp = () => {
      dragging.current = false
      document.removeEventListener('pointermove', onMove)
      document.removeEventListener('pointerup', onUp)
      document.removeEventListener('pointercancel', onUp)
    }

    document.addEventListener('pointermove', onMove)
    document.addEventListener('pointerup', onUp)
    document.addEventListener('pointercancel', onUp)
  }, [splitDir])

  const toggleDirection = useCallback(() => {
    setSplitDir(d => d === 'horizontal' ? 'vertical' : 'horizontal')
    setSplitRatio(DEFAULT_RATIO)
  }, [])

  const confirmDeploy = () => {
    setPhoneTab('chat')
    chat.confirm()
  }

  const fixWithAI = (message) => {
    setPhoneTab('chat')
    chat.send(message)
  }

  const showPanel = !!chat.pendingAutomation
  const visibleMessages = chat.messages.filter(m => !m.hidden)
  const isEmpty = visibleMessages.length === 0
  // Alfred's reply shows as soon as the message is sent. The real one takes over this row.
  const isWaiting = chat.isLoading && !chat.isConfirming && !visibleMessages.at(-1)?.isStreaming
  const rows = isWaiting ? [...visibleMessages, WAITING_REPLY] : visibleMessages

  const currentSolutions = visibleMessages.findLast(m => m.solutions)?.solutions.id
  const renderRow = (msg, i) => (
    <ChatMessage
      key={i}
      {...msg}
      onPickSolution={chat.pickSolution}
      areSolutionsOld={!!msg.solutions && msg.solutions.id !== currentSolutions}
      disabled={chat.isLoading || chat.isStreaming}
    />
  )
  const latest = (
    <>
      {chat.pendingAction && !chat.isStreaming && (
        <ActionConfirm actions={chat.pendingAction.actions} onAnswer={chat.answerAction} />
      )}
      {chat.isConfirming && <DeployBanner />}
      {chat.error && <div className={styles.error}><span>{chat.error}</span> <CopyButton text={chat.error} /></div>}
    </>
  )
  const ask = (message) => {
    openChat()
    chat.send(message)
  }
  // What a message from the workshop is about
  const automation = workshop.automations.list?.find(a => a.id === workshopItem) ?? (isPhone ? null : workshop.automations.list?.[0])
  const connection = workshop.connections.list?.find(c => c.id === workshopItem) ?? (isPhone ? null : workshop.connections.list?.[0])
  const improvement = workshop.improvements.list?.find(i => i.id === workshopItem) ?? (isPhone ? null : workshop.improvements.list?.[0])
  const about = { automations: automation, connections: connection, improvements: improvement }[workshopTab] // ideas are only noted, not talked about
  const input = (
    <ChatInput
      text={text}
      setText={setText}
      isCompact={view !== 'chat'}
      onSend={(message) => {
        if (view === 'workshop') return ask(about ? `About ${idForChat(about)}: ${message}` : message)
        setIsTalking(view === 'home')
        chat.send(message)
      }}
      onLoadForEdit={isAdmin ? setEditing : null}
      placeholder={view === 'workshop' ? (about ? `Tell Alfred about “${about.name}”` : 'Ask Alfred about your home') : view === 'home' && isPhone ? 'Ask Alfred…' : null}
      onStop={chat.canStop ? chat.stop : null}
      isStopping={chat.isStopping}
      disabled={chat.isLoading || chat.isStreaming}
      isDeploying={chat.isConfirming}
      isListening={voice.isListening}
      isFinishing={voice.isFinishing}
      transcript={voice.transcript}
      onStartListening={voice.startListening}
      onStopListening={voice.stopListening}
      hasRecognition={voice.hasRecognition}
      speechEngines={voice.speechEngines}
      speechEngine={voice.speechEngine}
      onChooseEngine={voice.setSpeechEngine}
      voiceError={voice.voiceError}
      onClearVoiceError={voice.clearVoiceError}
    />
  )

  const chatPane = (
    <div className={styles.chatPane}>
      <div className={styles.chatScroll} ref={view === 'chat' ? scrollRef : null}>
        {isEmpty ? !chat.isLoading && (
          <EmptyState onSuggestion={chat.send} isAdmin={isAdmin} />
        ) : (
          <div className={styles.messages}>
            {rows.map(renderRow)}
            {latest}
          </div>
        )}
      </div>
      {view === 'chat' && input}
    </div>
  )

  // The home screen shows what was asked there last, and the answer
  const lastAsked = rows.findLastIndex(m => m.role === 'user')
  const talk = isTalking && (
    <div className={styles.talk} ref={scrollRef}>
      {rows.slice(Math.max(lastAsked, 0)).map(renderRow)}
      {latest}
    </div>
  )
  // A second tap goes back to where the screen starts
  const go = (next) => {
    if (next === 'chat') return openChat()
    if (next === view) {
      setIsTalking(false)
      setHomeVisit(n => n + 1)
      if (isPhone) setWorkshopItem(null)
    }
    setView(next)
  }
  const navigation = <Navigation view={view} onChange={go} isBottom={isPhone} isAdmin={isAdmin} problems={workshop.problems} />

  const menu = (
    <AlfredMenu
      isFloating={isPhone}
      userName={user.name}
      isAdmin={isAdmin}
      hasVoice={voice.canReadAloud}
      isVoiceOn={voice.voiceEnabled}
      onToggleVoice={() => voice.setVoiceEnabled(v => !v)}
      onReset={view === 'chat' ? chat.reset : null}
      onOpenSpending={() => setShowSpending(true)}
      onOpenHistory={() => setShowHistory(true)}
      onOpenProfile={() => setShowProfile(true)}
    />
  )

  return (
    <>
      {isPhone ? menu : (
        <Header menu={menu} navigation={navigation} summary={view === 'home' && home.rooms && summarize(home.rooms)} />
      )}

      {showHistory && <HistoryPanel onClose={closeHistory} />}
      {showSpending && <SpendingPanel onClose={closeSpending} />}
      {showProfile && (
        <ProfilePanel
          user={user} version={version} onUserChange={onUserChange} onSignOut={onSignOut} onClose={closeProfile}
        />
      )}

      {isOutdated && <UpdateBanner />}
      {!registryAvailable && <StatusBanner />}

      {view === 'chat' && showPanel && isPhone && (
        <div className={styles.tabs} role="tablist">
          {[['chat', 'Chat'], ['yaml', 'Draft YAML']].map(([id, label]) => (
            <button
              key={id}
              role="tab"
              aria-selected={phoneTab === id}
              className={`${styles.tab} ${phoneTab === id ? styles.tabActive : ''}`}
              onClick={() => setPhoneTab(id)}
            >
              {label}
              {id === 'chat' && phoneTab !== 'chat' && chat.isStreaming && (
                <span className={styles.tabDot} aria-label="Reply in progress" />
              )}
            </button>
          ))}
        </div>
      )}

      {view === 'home' && isPhone && (
        <PhoneHome
          key={homeVisit}
          home={home}
          homeMap={homeMap}
          onAsk={ask}
          isAdmin={isAdmin}
          talk={talk}
          onCloseTalk={() => setIsTalking(false)}
          onOpenChat={openChat}
          input={input}
        />
      )}

      {view === 'home' && !isPhone && (
        <HomeView
          home={home}
          homeMap={homeMap}
          onAsk={ask}
          isAdmin={isAdmin}
          talk={talk}
          onCloseTalk={() => setIsTalking(false)}
          onOpenChat={openChat}
          problems={workshop.problems}
          onOpenWorkshop={() => {
            setWorkshopTab('automations')
            setView('workshop')
          }}
          input={input}
        />
      )}

      {view === 'workshop' && (
        <WorkshopView
          workshop={workshop}
          isPhone={isPhone}
          tab={workshopTab}
          onTab={(tab) => {
            setWorkshopTab(tab)
            setWorkshopItem(null)
          }}
          picked={workshopItem}
          onPick={setWorkshopItem}
          onAsk={ask}
          onEdit={item => setEditing({ id: item.id, name: item.name, kind: 'automation' })}
          input={input}
        />
      )}
      <ConfirmModal
        open={!!editing}
        title={`Start editing '${editing?.name}'?`}
        body="Your current chat will be cleared. This cannot be undone."
        confirmLabel="Start editing"
        onConfirm={() => {
          setEditing(null)
          openChat()
          chat.loadExistingForEdit(editing)
        }}
        onCancel={() => setEditing(null)}
      />

      {/* Stays mounted, which keeps edits to the draft */}
      {showPanel ? (
        <div
          ref={splitContainerRef}
          className={styles.splitContainer}
          style={{ flexDirection: splitDir === 'horizontal' ? 'row' : 'column', display: view === 'chat' ? undefined : 'none' }}
        >
          {/* Chat pane */}
          <div
            className={styles.splitChat}
            style={
              isPhone
                ? { flex: 1, display: phoneTab === 'chat' ? undefined : 'none' }
                : splitDir === 'horizontal'
                ? { width: `${splitRatio}%` }
                : { height: `${splitRatio}%` }
            }
          >
            {chatPane}
          </div>

          {/* Draggable divider */}
          <div
            className={`${styles.divider} ${splitDir === 'horizontal' ? styles.dividerH : styles.dividerV}`}
            style={isPhone ? { display: 'none' } : undefined}
            onPointerDown={startDrag}
          >
            <button
              className={styles.dirToggle}
              onPointerDown={e => e.stopPropagation()}
              onClick={toggleDirection}
              title={splitDir === 'horizontal' ? 'Switch to top / bottom' : 'Switch to left / right'}
            >
              {splitDir === 'horizontal' ? '⇅' : '⇄'}
            </button>
          </div>

          {/* Automation panel */}
          <div
            className={styles.splitPanel}
            style={isPhone && phoneTab !== 'yaml' ? { display: 'none' } : undefined}
          >
            <AutomationPanel
              automation={chat.pendingAutomation}
              onConfirm={confirmDeploy}
              onDismiss={chat.dismissAutomation}
              onYamlChange={chat.updateEditedYaml}
              onFixWithAI={fixWithAI}
              isConfirming={chat.isConfirming}
              isBusy={chat.isLoading || chat.isStreaming}
            />
          </div>
        </div>
      ) : (
        view === 'chat' && <div className={styles.fullChat}>{chatPane}</div>
      )}
      {isPhone && navigation}
    </>
  )
}
