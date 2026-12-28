// The v5 icon set (extracted from the inline sprite in "Sparrow RMS viewer v5 green.html"): 24 grid, drawn at 16px,
// stroke 1.7, round caps, currentColor. Size and stroke come from .sp-i in ui.css.
// Alone (no text beside it): pass `label` so it gets role="img" and a name; otherwise it is hidden from screen readers.
const SHAPES = {
  tree: <><rect x="4" y="4" width="5" height="5" rx="1"/><rect x="15" y="9" width="5" height="5" rx="1"/><rect x="15" y="15" width="5" height="5" rx="1"/><path d="M9 6.5h3v5h3M12 11.5v6h3"/></>,
  team: <><circle cx="9" cy="8" r="3"/><path d="M3 19c0-3.3 2.7-5 6-5s6 1.7 6 5"/><circle cx="17" cy="9" r="2.4"/><path d="M17 14c2.4 0 4 1.4 4 4"/></>,
  'chev-r': <><path d="M9 6l6 6-6 6"/></>,
  'chev-l': <><path d="M15 6l-6 6 6 6"/></>,
  'chev-d': <><path d="M6 9l6 6 6-6"/></>,
  doc: <><path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4"/></>,
  play: <><path d="M8 5l11 7-11 7z"/></>,
  list: <><path d="M5 7h14M5 12h10M5 17h14"/></>,
  bulb: <><path d="M9 18h6M10 21h4M12 3a6 6 0 00-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0012 3z"/></>,
  folder: <><path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/></>,
  bot: <><rect x="5" y="8" width="14" height="11" rx="3"/><path d="M12 8V5M9.5 13h.01M14.5 13h.01M9 16h6"/></>,
  cube: <><path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 12l8-4.5M12 12L4 7.5M12 12v9"/></>,
  spark: <><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM18 16l.8 2.2L21 19l-2.2.8L18 22l-.8-2.2L15 19l2.2-.8z"/></>,
  up: <><path d="M12 19V5M6 11l6-6 6 6"/></>,
  x: <><path d="M6 6l12 12M18 6L6 18"/></>,
  check: <><path d="M5 12.5l4.5 4.5L19 7.5"/></>,
  warn: <><path d="M12 4l9 16H3z"/><path d="M12 10v4M12 17h.01"/></>,
  more: <><path d="M5 12h.01M12 12h.01M19 12h.01"/></>,
  plus: <><path d="M12 5v14M5 12h14"/></>,
  minus: <><path d="M5 12h14"/></>,
  fit: <><path d="M4 9V5h4M20 9V5h-4M4 15v4h4M20 15v4h-4"/></>,
  download: <><path d="M12 4v11M7 11l5 5 5-5M5 20h14"/></>,
  sheet: <><rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 10h16M4 15h16M10 4v16"/></>,
  shield: <><path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/></>,
  'shield-ok': <><path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z"/><path d="M9 12l2 2 4-4"/></>,
  alert: <><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16h.01"/></>,
  search: <><circle cx="11" cy="11" r="6"/><path d="M20 20l-4-4"/></>,
  layers: <><path d="M12 4l9 5-9 5-9-5zM3 14l9 5 9-5"/></>,
  bolt: <><path d="M13 3L5 14h6l-1 7 8-11h-6z"/></>,
  panel: <><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16"/></>,
  help: <><circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 114 2c-.9.6-1.5 1-1.5 2M12 17h.01"/></>,
  cursor: <><path d="M5 3l14 7-6 2-2 6z"/></>,
  rect: <><rect x="4" y="5" width="16" height="14" rx="2"/></>,
  circle: <><circle cx="12" cy="12" r="8"/></>,
  comment: <><path d="M4 5h16v11H9l-5 4z"/></>,
  arrow: <><path d="M6 18L18 6M9 6h9v9"/></>,
  cloud: <><path d="M7 18a4 4 0 010-8 5.5 5.5 0 0110.5 1.5A3.3 3.3 0 0117 18z"/></>,
  pen: <><path d="M4 20l1-4L16 5l3 3L8 19z"/></>,
  hl: <><path d="M9 14l6-6 3 3-6 6H9zM5 20h6"/></>,
  text: <><path d="M5 6V4h14v2M12 4v16M9 20h6"/></>,
  sign: <><path d="M3 16c3 0 3-8 5-8s0 8 3 8 2-5 4-5 1 4 4 4M3 21h18"/></>,
  stamp: <><path d="M9 14h6l-1-5a3 3 0 10-4 0zM5 17h14v3H5z"/></>,
  assign: <><circle cx="10" cy="8" r="3.5"/><path d="M3 20c0-4 3-6 7-6s7 2 7 6M18 8v6M15 11h6"/></>,
}

export type IconName = keyof typeof SHAPES
export const ICON_NAMES = Object.keys(SHAPES) as IconName[]

export default function Icon({ name, label, className }: { name: IconName; label?: string; className?: string }) {
  return (
    <svg className={className ? `sp-i ${className}` : 'sp-i'} viewBox="0 0 24 24" {...(label ? { role: 'img', 'aria-label': label } : { 'aria-hidden': true })}>
      {SHAPES[name]}
    </svg>
  )
}
