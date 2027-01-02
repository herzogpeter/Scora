import { lengthOf, type EnsembleNote, type EnsembleScore, type Measure } from './ensembleTypes'

type Piece = { index: number; note: EnsembleNote }
export type Chain = Piece[]

// Match the playback and export tick grid, including Python's tie-to-even
// rounding at an exact half tick. Attack offsets never select a tie partner.
export function ticks(q: number) {
  const value = 10080 * q
  const whole = Math.floor(value)
  return value - whole === 0.5 ? whole + (whole % 2) : Math.round(value)
}

function lane(n: EnsembleNote) {
  return [n.track, n.voice, n.pitch, n.cents].join('/')
}

export function tieIndex(bars: Measure[]) {
  const byId = new Map<string, Chain>()
  const pending = new Map<string, { groups: Chain[]; next: number }>()
  let clock = 0
  for (const [index, bar] of bars.entries()) {
    if (pending.size || bar.notes.some((n) => n.tie)) {
      for (const note of [...bar.notes].sort((a, b) => a.start - b.start)) {
        const key = lane(note) + '/'
        const start = key + (clock + ticks(note.start))
        const queue = pending.get(start)
        if (!note.tie && !queue) continue
        const group = queue ? queue.groups[queue.next++] : []
        if (queue && queue.next === queue.groups.length) pending.delete(start)
        group.push({ index, note })
        byId.set(note.id, group)
        if (note.tie) {
          const end = key + (clock + ticks(note.start + note.duration))
          const lines = pending.get(end) ?? { groups: [], next: 0 }
          lines.groups.push(group)
          pending.set(end, lines)
        }
      }
    }
    clock += ticks(lengthOf(bar.meter))
  }
  return byId
}

// Apply only the lane correction across the tie. Every fragment retains its
// own duration, placement, lyric, velocity and technique.
export function correctTie(
  score: EnsembleScore,
  selected: EnsembleNote,
  changed: EnsembleNote,
  chain: Chain
) {
  if (chain.length < 2 || chain.at(-1)!.note.tie || !chain.some((p) => p.note === selected))
    throw Error('Check the tie before changing the whole note.')
  const ids = new Set(chain.map((p) => p.note.id))
  const pitchChanged = changed.pitch !== selected.pitch || changed.cents !== selected.cents
  const refinger = changed.pitch !== selected.pitch || changed.track !== selected.track
  const bars = score.bars.slice()
  const affected = new Set(chain.map((p) => p.index))
  for (const index of affected) {
    const bar = bars[index]
    const occupied = new Set(
      bar.notes.filter((n) => !ids.has(n.id) && lane(n) === lane(changed)).map((n) => ticks(n.start))
    )
    const notes = bar.notes.map((n) => {
      if (!ids.has(n.id)) return n
      if (occupied.has(ticks(n.start)))
        throw Error('Another note occupies this pitch and voice. Choose a different voice.')
      return {
        ...n,
        track: changed.track,
        voice: changed.voice,
        pitch: changed.pitch,
        cents: changed.cents,
        locked: true,
        confidence: null,
        alternatives: pitchChanged ? [] : n.alternatives,
        string: n === selected ? changed.string : refinger ? null : n.string,
        fret: n === selected ? changed.fret : refinger ? null : n.fret,
      }
    })
    bars[index] = { ...bar, notes }
  }
  const result = tieIndex(bars).get(selected.id)
  if (result?.length !== chain.length || result.some((p, i) => p.note.id !== chain[i].note.id))
    throw Error('That edit would join another tie or change a repeated attack.')
  return { ...score, bars }
}
