import { useState } from 'react'
import { manualChange, type ChangeType, type Entity, type ReviewItem, type ReviewState } from '../lib/reviewApi'
import Spinner from '../design/Spinner'

const types: Exclude<ChangeType, 'unresolved'>[] = ['set_connection', 'set_tag', 'set_field', 'add_flag', 'move_to_node', 'set_node_value', 'set_interlock', 'add_interlock', 'set_node_interlocks']
const split = (s: string) => s.split(',').map(x => x.trim()).filter(Boolean)
export default function ManualChangeForm({ jobId, item, entities, nodeIds, onDone }: { jobId: string; item: ReviewItem; entities: Entity[]; nodeIds: ReviewState['nodeIds']; onDone: () => void }) {
  const [type, setType] = useState<Exclude<ChangeType, 'unresolved'>>('set_tag')
  const [target, setTarget] = useState('')
  const [field, setField] = useState('')
  const [value, setValue] = useState('')
  const [extra, setExtra] = useState('')
  const [source, setSource] = useState('Reviewer clarification')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const selectedEntities = entities.filter(e => item.entityIds.includes(e.id) && e.agentId)
  const selectedNodes = item.nodeIds.map(id => nodeIds[id]).filter((x): x is string => !!x)
  const entityType = ['set_connection', 'set_tag', 'set_field', 'add_flag', 'move_to_node'].includes(type)
  const interlockType = type === 'set_interlock' || type === 'add_interlock'
  const options = entityType ? selectedEntities.map(e => ({id: e.agentId!, label: e.tag || e.agentId!})) : selectedNodes.map(id => ({id, label: id}))
  const fields: Record<string, string[]> = { set_field: ['type', 'description', 'category', 'attribute'], set_node_value: ['designIntent', 'designConditions.pressure', 'designConditions.temperature', 'designConditions.material', 'boundaryFrom', 'boundaryTo', 'reliefSetPressure'], set_interlock: ['kind', 'text', 'causeTags', 'finalElementTags'] }
  const activeField = fields[type]?.includes(field) ? field : fields[type]?.[0]
  const chosen = options.some(o => o.id === target) ? target : options[0]?.id ?? ''
  const submit = async () => {
    let tg: Record<string, unknown> = {}; let val: Record<string, unknown> = {}
    if (interlockType) tg = {ref: target.trim()}
    else if (type === 'move_to_node') tg = {entities: [chosen]}
    else tg = entityType ? {entity: chosen} : {node: chosen}
    switch (type) {
      case 'set_tag': val = {tag: value}; break
      case 'set_field': val = {field: activeField, value, ...(activeField === 'attribute' ? {key: extra} : {})}; break
      case 'add_flag': val = {text: value}; break
      case 'set_connection': case 'set_node_interlocks': val = {add: split(value), remove: split(extra)}; break
      case 'move_to_node': val = {node: value}; break
      case 'set_node_value': val = {field: activeField, value, source, ...(extra ? {key: extra} : {})}; break
      case 'set_interlock': val = {field: activeField, value: ['causeTags', 'finalElementTags'].includes(activeField) ? split(value) : value}; break
      case 'add_interlock': val = {kind: field, text: value, causeTags: split(extra), finalElementTags: split(source)}; break
    }
    setBusy(true); setError('')
    try { await manualChange(jobId, item.id, {type, target: tg, value: val, reason: 'Manual reviewer change'}); onDone() }
    catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  return <div className="ds-card ds-field"><b>Manual change · {item.id}</b>
    <label>Change type <select value={type} onChange={e => { setType(e.target.value as typeof type); setTarget(''); setField(''); setValue(''); setExtra(''); setSource(e.target.value === 'add_interlock' ? '' : 'Reviewer clarification') }}>{types.map(t => <option key={t} value={t}>{t.replaceAll('_', ' ')}</option>)}</select></label>
    {interlockType ? <label>Drawn interlock reference <input value={target} onChange={e => setTarget(e.target.value)} /></label> : <label>Target <select value={chosen} onChange={e => setTarget(e.target.value)}><option value="">Select a target</option>{options.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}</select></label>}
    {fields[type] && <label>Field <select value={activeField} onChange={e => setField(e.target.value)}>{fields[type].map(f => <option key={f}>{f}</option>)}</select></label>}
    {type === 'add_interlock' && <label>Kind <input value={field} onChange={e => setField(e.target.value)} /></label>}
    <label>{type === 'set_connection' || type === 'set_node_interlocks' ? 'Add IDs (comma separated)' : type === 'move_to_node' ? 'Destination node ID' : type === 'add_interlock' ? 'Description' : 'Value'} <input value={value} onChange={e => setValue(e.target.value)} /></label>
    {['set_connection', 'set_node_interlocks', 'set_field', 'set_node_value', 'add_interlock'].includes(type) && <label>{type === 'add_interlock' ? 'Cause tags (comma separated)' : type === 'set_field' || type === 'set_node_value' ? 'Key, if needed' : 'Remove IDs (comma separated)'} <input value={extra} onChange={e => setExtra(e.target.value)} /></label>}
    {(type === 'set_node_value' || type === 'add_interlock') && <label>{type === 'add_interlock' ? 'Final element tags (comma separated)' : 'Source'} <input value={source} onChange={e => setSource(e.target.value)} /></label>}
    {error && <p className="ds-callout" role="alert">{error}</p>}
    <div className="ds-savebar"><button type="button" className="ds-btn ds-btn--primary" disabled={busy || (!interlockType && !chosen)} onClick={() => void submit()}>Create change card</button> {busy && <Spinner label="Creating…" />}<button type="button" className="ds-btn" onClick={onDone}>Close</button></div>
  </div>
}
