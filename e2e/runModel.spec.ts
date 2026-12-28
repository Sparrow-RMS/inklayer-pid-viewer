import { expect, test } from '@playwright/test'
import { parseRunEvent, summarize, type RunEvent } from '../src/lib/runModel'
import fs from 'node:fs'
import path from 'node:path'

const fixture = JSON.parse(fs.readFileSync(path.join(process.cwd(), 'e2e', 'fixtures', 'run-events.json'), 'utf-8')) as { events: object[] }

// Pure functions, no browser. The fixture is a recorded job's events (no timestamps: this clock is synthetic, 1s per event).
const play = (events: unknown[]) => events.map((e, i) => parseRunEvent(e, 1000 * i)).filter((e): e is RunEvent => !!e)
const tilesRead = [16, 14, 6, 12, 13, 6]

test('counters equal the fixture values', () => {
  const s = summarize(play(fixture.events))
  expect(s.phase).toBe('done')
  expect(s.counters).toMatchObject({ pages: 1, tilesRead: 6, tilesTotal: 6, textItems: 59, vectorSegments: 101, entities: 37, entitiesFinal: true, linesTraced: 4, processes: 10, interlocks: 0, nodes: 3, errors: 0, warnings: 12 })
  expect(Object.values(s.tileMap)).toEqual(tilesRead)
  expect(s.stages.map((x) => x.status)).toEqual(['done', 'done', 'done', 'done', 'done', 'pending'])
})

test('running counters come from the stream lines only', () => {
  const s = summarize(play(fixture.events.slice(0, 5)))
  expect(s.phase).toBe('running')
  expect(s.counters.entities).toBe(16 + 14) // two tile lines so far (sightings, not the final merged count)
  expect(s.counters.entitiesFinal).toBe(false)
  expect(s.counters.nodes).toBeUndefined()
  expect(s.counters.linesTraced).toBeUndefined()
  expect(s.stages[0].status).toBe('active')
})

test('a result without warnings gives undefined, not 0', () => {
  const events = JSON.parse(JSON.stringify(fixture.events))
  delete events[events.length - 1].validation[0].counts.warning
  expect(summarize(play(events)).counters.warnings).toBeUndefined()
})
