import { User, Bot, Check, TriangleAlert } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import SolutionCards from './SolutionCards'
import TestResults from './TestResults'
import styles from './ChatMessage.module.css'

export default function ChatMessage({
  role, content, isStreaming, actions, solutions, tests, onChooseSolution, disabled,
}) {
  const isUser = role === 'user'

  return (
    <div className={`${styles.row} ${isUser ? styles.userRow : styles.assistantRow}`}>
      <div className={`${styles.avatar} ${isUser ? styles.userAvatar : styles.assistantAvatar}`}>
        {isUser ? <User size={16} /> : <Bot size={16} />}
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
              <SolutionCards {...solutions} onChoose={onChooseSolution} disabled={disabled} />
            )}
            {tests?.map((t, i) => <TestResults key={i} {...t} />)}
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown>
            {isStreaming && <span className={styles.cursor} />}
          </div>
        )}
        {isUser && isStreaming && <span className={styles.cursor} />}
      </div>
    </div>
  )
}
