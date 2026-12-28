import { useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { fuzzyRank, highlightParts } from '../lib/fuzzy'
import type { ReviewedNode } from './ChatPanel'
import NodeChip from './NodeChip'

export interface RecommendationSuggestion {
  text: string
  owner: string
  status: string
  /** The node it was written under; undefined when that node is no longer on the drawing. */
  node?: ReviewedNode
}

/**
 * "+ recommendation": a text box that lists matching recommendations already written on the drawing.
 * Enter on a highlighted suggestion copies it; Enter on the box (nothing highlighted) adds what was typed.
 */
export default function RecommendationAdder(props: {
  /** Null while the drawing's recommendations are still loading. */
  pool: RecommendationSuggestion[] | null
  disabled: boolean
  onAddNew: (text: string) => void
  onCopy: (suggestion: RecommendationSuggestion) => void
  onCancel: () => void
}) {
  const [text, setText] = useState('')
  const [active, setActive] = useState(-1)
  const inputRef = useRef<HTMLInputElement>(null)
  const matches = useMemo(() => (props.pool ? fuzzyRank(text, props.pool, (s) => s.text) : []), [props.pool, text])

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const step = e.key === 'ArrowDown' ? 1 : -1
      // -1 means no suggestion highlighted (the box itself); the cycle is -1, 0 .. n-1.
      setActive((a) => (matches.length === 0 ? -1 : ((a + 1 + step + matches.length + 1) % (matches.length + 1)) - 1))
    } else if (e.key === 'Enter') {
      if (e.nativeEvent.isComposing) return // Enter that confirms an IME word is not a submit
      e.preventDefault()
      if (props.disabled) return
      if (active >= 0 && matches[active]) props.onCopy(matches[active])
      else if (text.trim()) props.onAddNew(text.trim())
    } else if (e.key === 'Escape') {
      e.preventDefault()
      e.nativeEvent.stopPropagation() // the worksheet's own Esc (close it) listens on document and must not see this one
      props.onCancel()
    }
  }

  return (
    <div className="ws-adder">
      <input
        ref={inputRef}
        autoFocus
        aria-label="New recommendation"
        placeholder="Type a recommendation; similar ones from this drawing appear"
        value={text}
        onChange={(e) => {
          setText(e.target.value)
          setActive(-1)
        }}
        onKeyDown={onKeyDown}
      />
      {matches.length > 0 && (
        <ul className="ws-adder-list" role="listbox" aria-label="Similar recommendations">
          {matches.map((s, i) => (
            <li key={s.text} role="option" aria-selected={i === active}>
              <button type="button" className={i === active ? 'on' : ''} disabled={props.disabled} onClick={() => props.onCopy(s)} onMouseEnter={() => setActive(i)}>
                {s.node ? <NodeChip nodeNumber={s.node.nodeNumber} colorIndex={s.node.colorIndex} /> : <span className="ws-adder-nochip" />}
                <span className="ws-adder-text">
                  <span>{highlightParts(text, s.text).map((p, j) => (p.match ? <mark key={j}>{p.text}</mark> : p.text))}</span>
                  <small>{[s.owner, s.status].filter(Boolean).join(' · ')}</small>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="ws-adder-actions">
        <button type="button" disabled={props.disabled || !text.trim()} onClick={() => props.onAddNew(text.trim())}>
          Add as new
        </button>
        <button type="button" onClick={props.onCancel}>
          Cancel
        </button>
      </div>
      {props.pool === null && <small className="ws-adder-hint">Loading recommendations from the drawing…</small>}
    </div>
  )
}
