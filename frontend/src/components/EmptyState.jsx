import { Zap, Lightbulb, Thermometer, Shield, Stethoscope } from 'lucide-react'
import styles from './EmptyState.module.css'

const suggestions = [
  { icon: Lightbulb, text: 'Turn on the living room lights' },
  { icon: Thermometer, text: 'Set AC to 72 when I get home' },
  { icon: Shield, text: 'Lock doors and arm alarm at midnight' },
  { icon: Stethoscope, text: "Something's wrong with one of my automations" },
]

export default function EmptyState({ onSuggestion }) {
  return (
    <div className={styles.container}>
      <div className={styles.orbContainer}>
        <div className={styles.orb}>
          <Zap size={32} />
        </div>
        <div className={styles.orbRing} />
        <div className={styles.orbRing2} />
      </div>

      <h2 className={styles.title}>What would you like to do?</h2>
      <p className={styles.subtitle}>
        Tell me what to change and I'll do it now, describe an automation and I'll build it,
        or tell me what's going wrong and I'll find the cause.
      </p>

      <div className={styles.suggestions}>
        {suggestions.map(({ icon: Icon, text }) => (
          <button
            key={text}
            className={styles.suggestion}
            onClick={() => onSuggestion(text)}
          >
            <Icon size={16} className={styles.suggestionIcon} />
            <span>{text}</span>
          </button>
        ))}
      </div>

      <p className={styles.editHint}>
        Tip: type <kbd className={styles.kbd}>/</kbd> to edit an existing automation, script or scene.
      </p>
    </div>
  )
}
