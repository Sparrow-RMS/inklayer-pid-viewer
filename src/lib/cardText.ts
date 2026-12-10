import type { Card } from './reviewApi'

const onNode = (node: unknown) => (node ? ` on node ${node}` : '')
const words = (s: unknown) => String(s ?? '').replace(/([a-z])([A-Z])/g, '$1 $2').replaceAll('_', ' ').toLowerCase()

/** The one plain sentence a change card opens with (no change type codes, no JSON). */
export function cardHeadline(card: Card): string {
  const { type, target, value } = card.change
  switch (type) {
    case 'set_tag': return `Set the tag to ${value?.tag ?? '(empty)'}`
    case 'set_field': return `Change the ${words(value?.field) || 'field'} of an item`
    case 'set_connection': return 'Change what an item connects to'
    case 'add_flag': return 'Flag an item for a check'
    case 'move_to_node': return `Move items${value?.node ? ` to node ${value.node}` : ''}`
    case 'set_node_value': return `Record ${words(value?.field) || 'a value'}${onNode(target?.node)}`
    case 'set_node_interlocks': return `Change the interlocks${onNode(target?.node)}`
    case 'add_interlock': return `Add interlock${target?.ref ? ` ${target.ref}` : ''}`
    case 'set_interlock': return `Change interlock${target?.ref ? ` ${target.ref}` : ''}`
    case 'unresolved': return 'The agent could not settle this'
    case 'no_change': return 'No change needed'
  }
}

/** Why the agent did this: the reason, or for no-change cards its own reason value. */
export function cardReason(card: Card): string {
  const own = card.change.type === 'no_change' ? card.change.value?.reason : undefined
  return typeof own === 'string' ? own : card.change.reason ?? ''
}

/** Server check text without its rule code, e.g. "[V2-duplicate] ". */
export const plainCheck = (text: string) => text.replace(/\[[A-Z]\d+-[\w-]+\]\s*/g, '')
