import { useLayoutEffect, useRef, type KeyboardEvent } from 'react'
import { IconButton } from './Button'

/** Message box: a textarea that grows to about 4 lines then scrolls, and a round send button. Enter sends, Shift+Enter adds a line
 *  (not while an IME is composing). 16px text so iOS does not zoom. Wrap it in `<div className="sp-comp">` for the padded, safe-area bar. */
export function Composer({ value, onChange, onSend, placeholder, label = 'Message', sendLabel = 'Send', sendTip, disabled, sendDisabled }: {
  value: string
  onChange: (value: string) => void
  onSend: () => void
  placeholder?: string
  label?: string
  sendLabel?: string
  /** Tooltip for the send button, `Title||Body`. */
  sendTip?: string
  disabled?: boolean
  sendDisabled?: boolean
}) {
  const ref = useRef<HTMLTextAreaElement>(null)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 120)}px`
  }, [value])
  const canSend = !disabled && !sendDisabled && value.trim() !== ''
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
    e.preventDefault()
    if (canSend) onSend()
  }
  return (
    <div className="sp-cbox">
      <textarea ref={ref} rows={1} value={value} placeholder={placeholder} aria-label={label} disabled={disabled} onChange={(e) => onChange(e.target.value)} onKeyDown={onKeyDown} />
      <IconButton icon="up" label={sendLabel} tip={sendTip} className="sp-ibtn--send" disabled={!canSend} onClick={onSend} />
    </div>
  )
}
