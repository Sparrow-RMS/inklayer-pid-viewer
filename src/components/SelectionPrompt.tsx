import { useState } from 'react'
import type { Box } from '../lib/reviewApi'
import Icon from './Icon'
import Spinner from '../design/Spinner'

/** "Ask about selection": what the last drawn rectangle hit, and a box for the question. */
export default function SelectionPrompt({ selection, onAddComment, onCancel }: {
  selection: { ids: string[]; rect: Box } | null
  onAddComment: (text: string) => Promise<void>
  onCancel: () => void
}) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  if (!selection || selection.ids.length === 0)
    return (
      <div className="ds-notice">
        <span>{selection ? 'No items in that box. Draw another rectangle.' : 'Draw a rectangle with the rectangle tool to select items.'}</span>
        <button type="button" className="ds-btn ds-btn--text" onClick={onCancel}>Cancel</button>
      </div>
    )
  return (
    <div className="ds-notice ds-field">
      <p className="ds-body">{selection.ids.length} item{selection.ids.length === 1 ? '' : 's'} selected</p>
      <textarea aria-label="Your question about the selected items" value={text} rows={2} placeholder="What is wrong or missing here?" onChange={(e) => setText(e.target.value)} />
      {error && <p className="ds-callout" role="alert"><Icon name="warn" />Couldn't add the question: {error}</p>}
      <div className="ds-savebar">
        <button
          type="button"
          className="ds-btn ds-btn--primary"
          disabled={!text.trim() || busy}
          onClick={() => {
            setBusy(true)
            setError('')
            onAddComment(text.trim()).catch(e => setError((e as Error).message)).finally(() => setBusy(false))
          }}
        >
          Ask
        </button>
        {busy && <Spinner label="Adding the question…" />}
        <button type="button" className="ds-btn ds-btn--text" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  )
}
