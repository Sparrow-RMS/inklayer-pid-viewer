import type { GenerateState } from '../../lib/useWorksheetGeneration'
import Icon from '../Icon'

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** What Generate and the server say under the strip: errors, progress, the 423 lock note and the result of a run. */
export default function Messages({ error, generate, proposed, onClearGenerate, onCheckAgain }: { error: string | null; generate?: GenerateState; proposed: number; onClearGenerate: () => void; onCheckAgain: () => void }) {
  const generating = generate?.status === 'running'
  const generated = generate?.result
  if (!error && !generate) return null
  return (
    <div className="ds-ws-messages">
      {error && <p className="ds-callout ds-ws-error" role="alert"><Icon name="warn" /><span>{error}</span></p>}
      {generating && (
        <p className="ds-callout"><Icon name="clock" /><span>Drafting the worksheet for this node from the drawing, the C&E table and the study package. This usually takes 1–3 minutes.</span></p>
      )}
      {generate?.status === 'busy' && (
        <div className="ds-callout" role="status">
          <Icon name="clock" />
          <span>Another Generate is already running for this node (perhaps in another tab). Nothing was changed.</span>
          <button className="ds-btn" type="button" onClick={onCheckAgain}>Check again</button>
        </div>
      )}
      {generate?.status === 'failed' && <p className="ds-callout ds-ws-error" role="alert"><Icon name="warn" /><span>{generate.error}</span></p>}
      {generated && (
        <section className="ds-callout" aria-label="Generate result">
          <Icon name="check" />
          <div>
            <p>
              {(generated.added > 0 || generated.causesAdded > 0 || (!proposed && !generated.suppressed)) && (
                <>
                  Added {plural(generated.added, 'new row')}
                  {generated.causesAdded > 0 && <>; added {plural(generated.causesAdded, 'cause')} to {plural(generated.rowsExtended, 'existing row')}</>}
                  {generated.skipped > 0 && <>; skipped {plural(generated.skipped, 'repeat')}</>}. Review every row: severity, likelihood and owners are for the team.{' '}
                </>
              )}
              {proposed > 0 && (
                <>
                  {plural(proposed, 'proposal')} added to review (rows: {generated.proposedRows ?? 0}, causes: {generated.proposedCauses ?? 0}). Accept or reject each below.{' '}
                </>
              )}
              {!!generated.suppressed && (
                <>
                  {generated.suppressed} suggestion{generated.suppressed === 1 ? ' was' : 's were'} skipped because your team deleted or rejected them earlier.
                </>
              )}
            </p>
            {generated.warnings.map((w, i) => (
              <p key={i}>{w}</p>
            ))}
            {generated.notes && (
              <details>
                <summary>Notes from the draft</summary>
                <p>{generated.notes}</p>
              </details>
            )}
          </div>
          <button className="ds-btn ds-btn--text ds-btn--icon" type="button" onClick={onClearGenerate} aria-label="Dismiss"><Icon name="x" /></button>
        </section>
      )}
    </div>
  )
}
