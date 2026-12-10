// Stroke icons on a 16px grid; the same shapes as src/design/icons.svg (an inline map, so no sprite file has to be served).
const SHAPES = {
  doc: <><path d="M4 2.5h5l3 3v8H4z" /><path d="M9 2.5v3h3" /></>,
  check: <path d="M3 8.5l3.2 3L13 4.5" />,
  clock: <><circle cx="8" cy="8" r="6" /><path d="M8 4.5V8l2.5 1.5" /></>,
  down: <path d="M3.5 6L8 10.5 12.5 6" />,
  play: <path d="M5 3.5l7 4.5-7 4.5z" />,
  rect: <rect x="2.5" y="3.5" width="11" height="9" rx="1" strokeDasharray="2 2" />,
  nodes: <><circle cx="4" cy="8" r="1.8" /><circle cx="12" cy="4" r="1.8" /><circle cx="12" cy="12" r="1.8" /><path d="M5.7 7.2l4.6-2.4M5.7 8.8l4.6 2.4" /></>,
  x: <path d="M4 4l8 8M12 4l-8 8" />,
  dash: <path d="M4 8h8" />,
  warn: <><path d="M8 2.5l6 10.5H2z" /><path d="M8 6.5v3M8 11.3v.2" /></>,
  arrow: <path d="M6 3.5L10.5 8 6 12.5" />,
  left: <path d="M10 3.5L5.5 8 10 12.5" />,
  reply: <path d="M3 3.5h10v7H8l-3 2.5v-2.5H3z" />,
  more: <><circle cx="3.5" cy="8" r=".6" /><circle cx="8" cy="8" r=".6" /><circle cx="12.5" cy="8" r=".6" /></>,
}

export default function Icon({ name, className }: { name: keyof typeof SHAPES; className?: string }) {
  return <svg className={className ? `ds-icon ${className}` : 'ds-icon'} viewBox="0 0 16 16" aria-hidden="true">{SHAPES[name]}</svg>
}
