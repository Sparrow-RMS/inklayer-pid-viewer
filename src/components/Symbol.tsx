/** A Material Symbols icon, by name. */
export default function Symbol({ children, className = '' }: { children: string; className?: string }) {
  return <span aria-hidden="true" className={`material-symbol ${className}`}>{children}</span>
}
