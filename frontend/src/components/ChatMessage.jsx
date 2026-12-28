import { memo } from 'react'
import { User, Check, TriangleAlert } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { messageText } from '../hooks/copyText'
import AlfredFace from './AlfredFace'
import CopyButton from './CopyButton'
import SetupCard from './SetupCard'
import SolutionCards from './SolutionCards'
import TestResults from './TestResults'
import WorkingLine from './WorkingLine'
import styles from './ChatMessage.module.css'

function ChatMessage({
  role, content, isStreaming, working, actions, solutions, tests, setup, onPickSolution, areSolutionsOld, disabled,
}) {
  const isUser = role === 'user'
  // Busy with something other than writing its answer
  const text = isStreaming ? '' : messageText({ content, solutions, actions })
  const isWorking = isStreaming && (!!working || !content)

  return (
    <div data-message className={`${styles.row} ${isUser ? styles.userRow : styles.assistantRow}`}>
      <div className={`${styles.avatar} ${isUser ? styles.userAvatar : styles.assistantAvatar}`}>
        {isUser ? <User size={16} /> : <AlfredFace isWorking={isWorking} />}
      </div>
      <div className={`${styles.bubble} ${isUser ? styles.userBubble : styles.assistantBubble}`}>
        {isUser ? (
          <div className={styles.userContent}>{content}</div>
        ) : (
          <div className={styles.markdownContent}>
            {actions?.length > 0 && (
              <ul className={styles.actions}>
                {actions.map((action, i) => (
                  <li key={i} className={action.ok ? styles.actionOk : styles.actionFailed}>
                    {action.ok ? <Check size={14} /> : <TriangleAlert size={14} />}
                    <span>{action.text}</span>
                  </li>
                ))}
              </ul>
            )}
            {solutions && (
              <SolutionCards {...solutions} onPick={onPickSolution} isOld={areSolutionsOld} disabled={disabled} />
            )}
            {tests?.map((t, i) => <TestResults key={i} {...t} />)}
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown>
            {setup && !isStreaming && <SetupCard {...setup} />}
            {isWorking && <WorkingLine key={working} working={working} />}
            {isStreaming && !isWorking && <span className={styles.cursor} />}
          </div>
        )}
        {isUser && isStreaming && <span className={styles.cursor} />}
      </div>
      {text && <CopyButton text={text} label="Copy message" />}
    </div>
  )
}

// Reading Markdown is slow, and the app renders on every key press and every word of a reply
export default memo(ChatMessage)
