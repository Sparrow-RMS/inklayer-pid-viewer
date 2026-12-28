/** The one loading indicator. `label` is always the accessible name; it is also shown unless `showLabel` is false. */
export default function Spinner({ label, size = 'sm', showLabel = true }: { label: string; size?: 'sm' | 'md'; showLabel?: boolean }) {
  return (
    <span className={`ds-spinner ds-spinner--${size}`} role="status" aria-label={label}>
      <span className="ds-spinner-ring" aria-hidden="true" />
      {showLabel && <span className="ds-spinner-label">{label}</span>}
    </span>
  )
}
