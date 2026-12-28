import { useState, useEffect } from 'react'
import { Cog, X, Copy, Check, Rocket, ShieldCheck, AlertTriangle, AlertCircle, ChevronDown, ChevronRight, FlaskConical, Wand2 } from 'lucide-react'
import DraftDiff from './DraftDiff'
import useDraftDiff from '../hooks/useDraftDiff'
import styles from './AutomationPanel.module.css'

export default function AutomationPanel({ automation, onConfirm, onDismiss, onYamlChange, onFixWithAI, isConfirming, isBusy }) {
  const kind = automation.kind || 'automation'
  const [yaml, setYaml] = useState(automation.editedYaml ?? automation.yaml)
  const [copied, setCopied] = useState(false)
  const [validation, setValidation] = useState(null)   // null | { valid, errors, warnings, missing_entities }
  const [isValidating, setIsValidating] = useState(false)
  const [showWarnings, setShowWarnings] = useState(true)
  const [view, setView] = useState(null)   // 'changes' | 'edit' | null: changes if there are any

  const isExisting = !!automation.is_existing
  const diff = useDraftDiff({ enabled: isExisting, id: automation.id, kind, yaml, refresh: `${view} ${isConfirming}` })
  const isUnchanged = diff?.added === 0 && diff.removed === 0
  const shownView = !isExisting ? 'edit' : view ?? (isUnchanged ? 'edit' : 'changes')

  // When the LLM pushes a new automation, reset to it
  useEffect(() => {
    setYaml(automation.editedYaml ?? automation.yaml)
    setValidation(null)
    setView(automation.editedYaml ? 'edit' : null)
  }, [automation.id, automation.yaml, automation.editedYaml])

  const handleChange = (e) => {
    const val = e.target.value
    setView('edit')   // stay here once there is a change to show
    setYaml(val)
    setValidation(null)
    onYamlChange(val)
  }

  const copyYaml = async () => {
    try {
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(yaml)
      } else {
        // The Clipboard API doesn't exist over plain HTTP on a LAN address
        const el = document.createElement('textarea')
        el.value = yaml
        el.style.position = 'fixed'
        el.style.opacity = 0
        document.body.append(el)
        el.select()
        const ok = document.execCommand('copy')
        el.remove()
        if (!ok) return
      }
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch { /* clipboard unavailable — ignore */ }
  }

  const runValidation = async () => {
    setIsValidating(true)
    setValidation(null)
    try {
      const resp = await fetch('api/validate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ yaml, kind }),
      })
      const result = await resp.json()
      setValidation(result)
      setShowWarnings(true)
    } catch (err) {
      setValidation({ valid: false, errors: [`Validation request failed: ${err.message}`], warnings: [], missing_entities: [] })
    } finally {
      setIsValidating(false)
    }
  }

  const handleTabKey = (e) => {
    if (e.key !== 'Tab') return
    e.preventDefault()
    const el = e.target
    const start = el.selectionStart
    const end = el.selectionEnd
    const newVal = yaml.slice(0, start) + '  ' + yaml.slice(end)
    setView('edit')
    setYaml(newVal)
    onYamlChange(newVal)
    // Restore cursor position after React re-render
    requestAnimationFrame(() => {
      el.selectionStart = el.selectionEnd = start + 2
    })
  }

  const isDirty = yaml !== automation.yaml

  const titleLabel = isExisting
    ? `Editing · ${automation.name || automation.id}`
    : (automation.name || `Proposed ${kind[0].toUpperCase()}${kind.slice(1)}`)
  const badgeLabel = isExisting
    ? (isDirty ? 'Editing existing · unsaved' : 'Editing existing')
    : (isDirty ? 'Edited locally' : 'Ready to deploy')
  const filenameLabel = `${kind}.yaml`
  const deployLabel = isExisting
    ? `Update ${kind} in Home Assistant`
    : `Deploy ${kind} to Home Assistant`

  const validationIcon = () => {
    if (!validation) return null
    if (validation.valid && validation.warnings.length === 0) return <Check size={13} className={styles.iconOk} />
    if (validation.valid) return <AlertTriangle size={13} className={styles.iconWarn} />
    return <AlertCircle size={13} className={styles.iconErr} />
  }

  return (
    <div className={styles.panel}>
      <div className={styles.header}>
        <div className={styles.headerLeft}>
          <div className={styles.icon}>
            <Cog size={16} />
          </div>
          <div>
            <h3 className={styles.title}>{titleLabel}</h3>
            <span className={styles.badge}>
              {badgeLabel}
            </span>
          </div>
        </div>
        <button className={styles.closeBtn} onClick={onDismiss} title="Dismiss panel">
          <X size={15} />
        </button>
      </div>

      {automation.description && (
        <p className={styles.description}>{automation.description}</p>
      )}
      {automation.warning && (
        <p className={styles.riskNote} role="note">
          <AlertTriangle size={14} /> <span>{automation.warning}</span>
        </p>
      )}

      <div className={styles.yamlBlock}>
        <div className={styles.yamlHeader}>
          <span className={styles.filename}>{filenameLabel}</span>
          <div className={styles.yamlActions}>
            {isExisting && (
              <div className={styles.views} role="group" aria-label="Show">
                <button
                  className={styles.view}
                  aria-pressed={shownView === 'changes'}
                  onClick={() => setView('changes')}
                >
                  Changes
                  {diff?.added > 0 && <span className={styles.added}>+{diff.added}</span>}
                  {diff?.removed > 0 && <span className={styles.removed}>−{diff.removed}</span>}
                </button>
                <button className={styles.view} aria-pressed={shownView === 'edit'} onClick={() => setView('edit')}>
                  Edit
                </button>
              </div>
            )}
            {isDirty && <span className={styles.dirtyPill}>unsaved edits</span>}
            <button className={styles.iconBtn} onClick={copyYaml} title="Copy YAML">
              {copied ? <Check size={13} /> : <Copy size={13} />}
            </button>
          </div>
        </div>

        {shownView === 'changes' ? <DraftDiff diff={diff} /> : (
          <textarea
            className={styles.editor}
            value={yaml}
            onChange={handleChange}
            onKeyDown={handleTabKey}
            aria-label="Draft YAML"
            spellCheck={false}
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="off"
          />
        )}
      </div>

      {/* Validation result */}
      {validation && (
        <div className={`${styles.validResult} ${validation.valid ? styles.validOk : styles.validFail}`}>
          <div className={styles.validTitleRow}>
            <div className={styles.validTitle}>
              {validationIcon()}
              {validation.valid
                ? validation.warnings.length === 0 ? 'Looks good' : 'Valid with warnings'
                : `${validation.errors.length} error${validation.errors.length !== 1 ? 's' : ''} found`
              }
            </div>
            {(validation.errors.length > 0 || validation.warnings.length > 0) && (
              <button
                className={styles.fixBtn}
                onClick={() => {
                  const issues = [
                    ...validation.errors.map(e => `Error: ${e}`),
                    ...validation.warnings.map(w => `Warning: ${w}`),
                  ].join('\n')
                  onFixWithAI(`The YAML validator found the following issues — please fix them:\n\n${issues}`)
                }}
              >
                <Wand2 size={11} /> Ask Claude to fix
              </button>
            )}
          </div>
          {validation.errors.map((e, i) => (
            <p key={i} className={styles.validError}><AlertCircle size={11} /> {e}</p>
          ))}
          {validation.warnings.length > 0 && (
            <>
              <button className={styles.warnToggle} onClick={() => setShowWarnings(v => !v)}>
                {showWarnings ? <ChevronDown size={11} /> : <ChevronRight size={11} />}
                {validation.warnings.length} warning{validation.warnings.length !== 1 ? 's' : ''}
              </button>
              {showWarnings && validation.warnings.map((w, i) => (
                <p key={i} className={styles.validWarn}><AlertTriangle size={11} /> {w}</p>
              ))}
            </>
          )}
        </div>
      )}

      <div className={styles.footer}>
        <button
          className={`${styles.validateBtn} ${isValidating ? styles.validating : ''}`}
          onClick={runValidation}
          disabled={isValidating}
        >
          {isValidating
            ? <><span className={styles.spinner} /> Checking…</>
            : <><ShieldCheck size={14} /> Validate YAML</>
          }
        </button>
        {kind !== 'scene' && (  // a scene has no logic to simulate
          <button
            className={styles.validateBtn}
            onClick={() => onFixWithAI(`Test this ${kind} with simulated scenarios and tell me if it does what it should.`)}
            disabled={isBusy}
            title="Try it on fake devices; nothing real is touched"
          >
            <FlaskConical size={14} /> Test
          </button>
        )}
        <button
          className={styles.deployBtn}
          onClick={onConfirm}
          disabled={isConfirming}
        >
          {isConfirming
            ? <><span className={styles.spinner} /> Deploying…</>
            : <><Rocket size={14} /> {deployLabel}</>
          }
        </button>
      </div>

      <div className={styles.glowTop} />
    </div>
  )
}
