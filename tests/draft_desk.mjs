// Small offline checks for the real UI components without launching a browser.
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { fileURLToPath } from 'node:url'
import { transformSync } from 'rolldown/utils'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

registerHooks({
  resolve(name, context, next) {
    if (name.startsWith('.') && context.parentURL?.includes('/ui/')) {
      for (const ext of ['.ts', '.tsx']) {
        const url = new URL(name + ext, context.parentURL)
        if (existsSync(url)) return { url: url.href, shortCircuit: true }
      }
    }
    return next(name, context)
  },
  load(url, context, next) {
    if (url.endsWith('.css')) return { shortCircuit: true, format: 'module', source: '' }
    if (/\.tsx?$/.test(url)) {
      const path = fileURLToPath(url)
      const result = transformSync(path, readFileSync(path, 'utf8'))
      assert.deepEqual(result.errors, [])
      return { format: 'module', source: result.code, shortCircuit: true }
    }
    return next(url, context)
  },
})

const { clicks, interval, excerpt, barAt, openingPulses } = await import('../ui/passageTiming.ts')
const { priorities, durationMs } = await import('../ui/draftCues.ts')
const { Ensemble } = await import('../ui/Ensemble.tsx')
const { EnsembleRhythm } = await import('../ui/EnsembleRhythm.tsx')
const note = {
  id: 'n',
  fret: null,
  string: null,
  pitch: 69,
  voice: 1,
  cents: 0,
  duration: 1,
  start: 0,
  offset: 0,
  track: 'fl',
  technique: '',
  confidence: 0.54,
  tie: false,
  locked: false,
  alternatives: [
    { track: 'fl', support: 0.52 },
    { track: 'ob', support: 0.49 },
  ],
}
const bar = {
  start: 1,
  end: 3,
  meter: '4/4',
  key: 'C major',
  notes: [note],
  bpm: 120,
  swing: 0.5,
  chords: [],
  section: '',
  pulses: [0.15, 0.5, 0.85],
}
const score = {
  id: 'desk',
  audio: true,
  title: 'Local draft',
  tracks: [
    { id: 'fl', name: 'Flute', family: 'woodwind', transpose: 0, clef: 'treble' },
    { id: 'ob', name: 'Oboe', family: 'woodwind', transpose: 0, clef: 'treble' },
  ],
  bars: [
    bar,
    {
      ...bar,
      start: 3,
      end: 5,
      pulses: [],
      notes: [
        { ...note, id: 'pinned', locked: true },
        { ...note, id: 'short', duration: 0.125, alternatives: [], confidence: null },
        { ...note, id: 'reattack', start: 0.125, confidence: 0.94, alternatives: [] },
      ],
    },
  ],
}
const before = structuredClone(score)
assert.deepEqual(
  clicks(score, 1, 3).map((c) => c.at),
  [1, 1.3, 2, 2.7]
)
assert.deepEqual(
  clicks(score, 3, 4.5).map((c) => c.at),
  [3, 3.5, 4]
)
assert.deepEqual(interval(score, 0), { from: 1, to: 5 })
assert.deepEqual(
  openingPulses(score, 0.5, '4/4').map((o) => o.seconds),
  [1, 1.3, 2, 2.7, 3, 3.5, 4, 4.5]
)
assert.deepEqual(openingPulses(score, 2, '4/4'), [
  { pickup: 0, seconds: 1 },
  { pickup: 2, seconds: 1.3 },
])
assert.deepEqual(openingPulses(score, 1, '3/'), [])
assert.equal(barAt(score, 3), 1)
assert.equal(barAt(score, 2.99), 0)
assert.deepEqual(
  excerpt(
    [
      { start: 0, end: 1 },
      { start: 0.25, end: 2 },
      { start: 2, end: 4 },
      { start: 3, end: 4 },
    ],
    1,
    3
  ),
  [
    { start: 0, end: 1 },
    { start: 1, end: 2 },
  ]
)
assert.equal(durationMs(bar, note), 300)
const queue = priorities(score)
assert.deepEqual(
  queue.map((p) => p.index),
  [1, 0]
)
assert.deepEqual(
  queue[0].cues.map((c) => c.note.id),
  ['short', 'reattack']
)
assert.deepEqual(queue[1].cues[0].reasons, ['Low estimate', 'Check staff'])
assert(queue[0].cues[0].reasons.includes('Short release'))
// A later attack can meet the release at the bar line or fall under a
// longer note even though the intervening short note has finished.
const clear = { ...note, confidence: null, alternatives: [] }
const boundary = priorities({
  ...score,
  bars: [
    {
      ...bar,
      notes: [
        { ...clear, id: 'long', duration: 4 },
        { ...clear, id: 'intervening', start: 1, locked: true },
        { ...clear, id: 'nested', start: 3, duration: 0.5 },
      ],
    },
    {
      ...score.bars[1],
      notes: [
        { ...clear, id: 'edge' },
        { ...clear, id: 'later', start: 1, offset: 0.125 },
        { ...clear, id: 'separate', voice: 2 },
      ],
    },
  ],
})
assert.deepEqual(
  boundary.flatMap((b) => b.cues.map((c) => c.note.id)),
  ['nested', 'edge']
)
const html = renderToStaticMarkup(createElement(Ensemble, { initial: score }))
for (const text of [
  'Hear Recording',
  'Hear Draft',
  'Hear Together',
  'Passages to check',
  'Check staff',
  'ens-beats',
])
  assert(html.includes(text), text)
const ctx = { score, index: 0, track: score.tracks[0] }
const rhythm = renderToStaticMarkup(createElement(EnsembleRhythm, { ctx }))
for (const text of [
  'Written pulse',
  'Pickup before downbeat',
  'Hear Current',
  'Preview reading',
  'First draft',
])
  assert(rhythm.includes(text), text)
assert.deepEqual(score, before)
console.log('Draft desk, timing, clip bounds, queue and Rhythm component checks passed.')

const { revise } = await import('../ui/revision.ts')
const { LocalRevision } = await import('../ui/LocalRevision.tsx')
const passage = renderToStaticMarkup(
  createElement(LocalRevision, { ctx: { ...ctx, score: { ...score, captured: true } } })
)
for (const text of ['Listen again', 'Compare raw detections', 'Independent second draft', 'Previous save'])
  assert(passage.includes(text), text)
const proposal = { bar: 0, id: 'n', pitch: 70, duration: 1 }
const edited = revise(score, 0, 1, proposal)
assert(edited.bars[0].notes[0].locked)
assert.equal(edited.bars[0].notes[0].confidence, null)
assert.deepEqual(edited.bars[0].notes[0].alternatives, [])
assert.equal(edited.bars[0].notes[0].pitch, 70)
assert.equal(edited.bars[1], score.bars[1])
assert.equal(revise(score, 0, 1, { ...proposal, pitch: 69, duration: 0.75 }).bars[0].notes[0].duration, 0.75)
for (const bad of [{ pitch: 60 }, { duration: -1 }, { bar: 1 }, { id: 'stale' }, { duration: 1.5 }])
  assert.throws(() => revise(score, 0, 1, { ...proposal, ...bad }))
assert.throws(() => revise(edited, 0, 1, proposal))
assert.deepEqual(score, before)
console.log('Revision controls, pinning, change validation and immutable draft checks passed.')

// Trace the actual scheduling calls without opening any device or rendering PCM.
const { schedule } = await import('../ui/passageAudio.ts')
const starts = [],
  fades = []
const param = () => ({
  value: 0,
  setValueAtTime() {},
  exponentialRampToValueAtTime() {},
  linearRampToValueAtTime(value, when) {
    if (value === 0) fades.push(when)
  },
})
const node = () => ({
  connect(other) {
    return other
  },
  gain: param(),
  frequency: param(),
  Q: param(),
  setPeriodicWave() {},
  start(when, offset, span) {
    starts.push({ kind: this.buffer ? 'mix' : this.frequency.value, when, offset, span })
  },
  stop() {},
})
const clock = {
  currentTime: 2,
  destination: node(),
  sampleRate: 44100,
  createGain: node,
  createOscillator: node,
  createDynamicsCompressor: node,
  createBufferSource: node,
  createBiquadFilter: node,
  createPeriodicWave() {},
}
const events = [
  { ...note, start: 0.5, end: 1.5, velocity: 80 },
  { ...note, start: 3, end: 4, velocity: 80 },
]
const take = {
  name: 'A',
  pulse: score,
  recording: {},
  plan: {
    events,
    tracks: [{ ...score.tracks[0], family: 'other', program: 0 }],
    tuning: 440,
  },
}
const position = schedule(clock, [take, { name: 'B', recording: {} }], 1, 3)
const origin = 2.065
assert.deepEqual(
  starts.map((s) => s.kind),
  ['mix', 440, 1480, 930, 930, 930, 'mix']
)
for (const [i, delay] of [0, 0, 0, 0.3, 1, 1.7, 2.3].entries())
  assert(Math.abs(starts[i].when - origin - delay) < 1e-9)
assert.equal(starts[0].span, 2)
assert.equal(starts[0].offset, 0)
assert.deepEqual(
  fades.map((x) => Math.round((x - origin) * 1000)),
  [2000, 4300]
)
assert.equal(position(origin + 1).at, 2)
assert.equal(position(origin + 2.14).gap, true)
assert.equal(position(origin + 2.31).name, 'B')
assert(Math.abs(position(origin + 2.31).at - 1.01) < 1e-9)
assert.equal(position(origin + 4.301), null)
for (const invalid of [
  [],
  [take, take, take],
  [{ ...take, plan: { ...take.plan, events: Array(513).fill(events[0]) } }],
])
  assert.throws(() => schedule(clock, invalid, 1, 3))
assert.throws(() => schedule(clock, [take], 1, 14))
assert.equal(starts.length, 7)
assert(html.includes('Hear Recording → Draft'))
console.log('Start times, A/B restart, carry-in, fades, passage limits and score/click/mix sync passed.')

// A doubled unison in the same voice, another staff and a fresh repeated
// attack all meet at the new bar line. Only the middle chain may move.
const { tieIndex, correctTie, ticks } = await import('../ui/ensembleTies.ts')
const { tiedDurationMs } = await import('../ui/draftCues.ts')
const piece = (id, fields = {}) => ({ ...note, id, ...fields })
const split = {
  ...score,
  bars: [
    {
      ...bar,
      pulses: [],
      notes: [
        piece('a', { start: 2, duration: 2, tie: true, offset: 0.25 }),
        piece('b', { start: 3, duration: 1, tie: true, lyric: 'la' }),
        piece('c', { start: 3, duration: 1, tie: true, track: 'ob' }),
      ],
    },
    {
      ...bar,
      pulses: [],
      start: 3,
      end: 5,
      notes: [
        piece('a2', { duration: 1 }),
        piece('b2', { duration: 0.5, tie: true }),
        piece('c2', { track: 'ob' }),
        piece('fresh', { duration: 0.25 }),
        piece('b3', { start: 0.5, duration: 1, velocity: 55 }),
        piece('occupied', { pitch: 70 }),
      ],
    },
  ],
}
const copy = structuredClone(split)
const ties = tieIndex(split.bars)
assert.deepEqual(
  ties.get('b2').map((p) => p.note.id),
  ['b', 'b2', 'b3']
)
assert.deepEqual(
  ties.get('a2').map((p) => p.note.id),
  ['a', 'a2']
)
assert.deepEqual(
  ties.get('c2').map((p) => p.note.id),
  ['c', 'c2']
)
assert.equal(ties.has('fresh'), false)
assert.equal(tiedDurationMs(split.bars, ties.get('a')), 1375)
assert.equal(tiedDurationMs(split.bars, ties.get('b')), 1250)
assert.deepEqual(
  priorities(split, ties)
    .flatMap((q) => q.cues.map((c) => c.note.id))
    .sort(),
  ['a', 'b', 'c', 'fresh', 'occupied']
)
const middle = split.bars[1].notes[1]
const fixed = correctTie(
  split,
  middle,
  { ...middle, track: 'ob', voice: 2, pitch: 72, cents: -12 },
  ties.get('b2')
)
for (const [i, b] of fixed.bars.entries())
  for (const [j, n] of b.notes.entries()) {
    const source = copy.bars[i].notes[j]
    if (!['b', 'b2', 'b3'].includes(n.id)) assert.deepEqual(n, source)
    else
      assert.deepEqual(n, {
        ...source,
        track: 'ob',
        voice: 2,
        pitch: 72,
        cents: -12,
        locked: true,
        confidence: null,
        alternatives: [],
      })
  }
assert.throws(() => correctTie(split, middle, { ...middle, pitch: 70 }, ties.get('b2')), /occupies/)
const dangling = structuredClone(split)
dangling.bars[1].notes[4].tie = true
const broken = tieIndex(dangling.bars)
assert.throws(
  () => correctTie(dangling, dangling.bars[1].notes[1], { ...middle, pitch: 71 }, broken.get('b2')),
  /Check the tie/
)
assert.deepEqual(split, copy)
assert.equal(ticks(0.5 / 10080), 0)
assert.equal(ticks(1.5 / 10080), 2)
assert.equal(ticks(2.5 / 10080), 2)
console.log('Tie navigation, durations, unisons, linked correction, collision and open-tie guards passed.')

// Inspect the real transcription controls and the state before any permission.
const { ModePicker, RemoteSettings, Sessions, settings, Revisit } = await import('../ui/AstraDesk.tsx')
const picker = renderToStaticMarkup(createElement(ModePicker, { mode: 'local', change() {} }))
for (const name of ['Local', 'Quick', 'Studio', 'Meticulous · Experimental']) assert(picker.includes(name))
assert(/value="local" selected/.test(picker))
for (const [mode, n, limit] of [
  ['quick', 1, 10],
  ['studio', 1, 40],
  ['meticulous', 2, 60],
]) {
  const options = renderToStaticMarkup(createElement(RemoteSettings, { mode }))
  assert(options.includes(n + ' × up to ' + limit + ' min'))
  assert(options.includes('Instrument roster'))
  const data = new FormData()
  for (const [key, value] of Object.entries({
    minutes: '8',
    listeners: n,
    focus: 'full',
    'use-bpm': 'lock',
    'value-bpm': '92',
    'use-style': 'auto',
    'value-style': 'ignored',
    title: 'never shared',
  }))
    data.set(key, value)
  const saved = settings(mode, data)
  assert.deepEqual(saved.guidance, { bpm: { use: 'lock', value: '92' } })
  assert(!JSON.stringify(saved).includes('never shared'))
  const j = {
    id: 'x',
    title: 'Private title',
    offset: 0,
    options: saved,
    ticket: 'nonce',
    state: 'ready',
    message: 'Prepared',
    per_reader: limit,
    budget: 8,
    elapsed: 0,
    parts: ['Piano'],
    preferred: [],
    passages: [
      { start: 0, end: 2, done: false, readers: [{ calls: 0, seconds: 0, versions: [] }], disagreements: [] },
    ],
  }
  const ui = renderToStaticMarkup(createElement(Sessions, { initial: j }))
  assert(ui.includes('Job cap 8 min'))
  assert(ui.includes('bpm · lock · 92'))
  assert(ui.includes('I authorize this material'))
  assert(/disabled=""[^>]*>Start Astra/.test(ui))
}
const revisit = renderToStaticMarkup(createElement(Revisit, { ctx: { ...ctx, dirty: true } }))
assert(revisit.includes('Save edits first'))
console.log('Default Local, three opt-in modes, saved settings, consent and unsaved edit safeguards passed.')
