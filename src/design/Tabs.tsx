import type { KeyboardEvent } from 'react'

export type TabItem = { id: string; label: string; count?: number }

/** Underline tabs (role=tablist). Arrow keys, Home and End move and select. Tab ids are `${idBase}-tab-${id}`; point each panel at
 *  `id="${idBase}-panel-${id}"`, role="tabpanel" and aria-labelledby the tab id. */
export function Tabs({ idBase, tabs, value, onChange, label, tourTarget }: { idBase: string; tabs: TabItem[]; value: string; onChange: (id: string) => void; label: string; tourTarget?: string }) {
  const move = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = tabs.findIndex((t) => t.id === value)
    const next = e.key === 'ArrowRight' ? (i + 1) % tabs.length : e.key === 'ArrowLeft' ? (i - 1 + tabs.length) % tabs.length : e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : -1
    if (next < 0) return
    e.preventDefault()
    onChange(tabs[next].id)
    document.getElementById(`${idBase}-tab-${tabs[next].id}`)?.focus()
  }
  return (
    <div className="sp-tabs" data-tour={tourTarget} role="tablist" aria-label={label} onKeyDown={move}>
      {tabs.map((t) => (
        <button key={t.id} type="button" role="tab" id={`${idBase}-tab-${t.id}`} className="sp-tab" aria-selected={t.id === value} aria-controls={`${idBase}-panel-${t.id}`} tabIndex={t.id === value ? 0 : -1} onClick={() => onChange(t.id)}>
          {t.label}
          {t.count !== undefined && <span className="sp-tab-count">{t.count}</span>}
        </button>
      ))}
    </div>
  )
}
