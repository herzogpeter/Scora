import { ticks } from './ensembleTies'
import { lengthOf, type EnsembleScore } from './ensembleTypes'

export type Change = { bar: number; id: string; pitch: number; duration: number; reason: string }

// A review can only change the pitch OR release of the indicated original note.
// Recheck protection before making even a temporary audition copy.
export function revise(score: EnsembleScore, first: number, count: number, change: Change) {
  const { bar: index, id, duration, pitch } = change
  const bar = score.bars[index]
  const n = bar?.notes.find((note) => note.id === id)
  const staff = score.tracks.find((t) => t.id === n?.track)
  const invalid = () => Error('This suggestion no longer fits the selected note.')
  if (
    !Number.isInteger(index) ||
    index < first ||
    index >= first + count ||
    !n ||
    !staff ||
    bar.protected ||
    n.locked ||
    n.lyric ||
    n.tie ||
    n.technique ||
    n.string ||
    n.offset ||
    n.tuplet ||
    n.cents ||
    staff.family === 'drums' ||
    staff.clef === 'percussion' ||
    !Number.isInteger(pitch) ||
    pitch < staff.low ||
    pitch > staff.high ||
    !Number.isFinite(duration) ||
    duration <= 0 ||
    n.start + duration > lengthOf(bar.meter) ||
    (pitch === n.pitch
      ? ![0.25, 0.5].some((d) => Math.abs(Math.abs(duration - n.duration) - d) < 1e-9)
      : Math.abs(n.pitch - pitch) !== 1 || duration !== n.duration)
  )
    throw invalid()
  const previous = score.bars[index - 1]
  const incoming = [previous, bar].some((b) =>
    b?.notes.some(
      (m) =>
        m.tie &&
        m.track === n.track &&
        m.voice === n.voice &&
        ticks(m.start + m.duration) === ticks(b === bar ? n.start : lengthOf(b.meter)) &&
        (b === bar || ticks(n.start) === 0)
    )
  )
  const collision = bar.notes.some(
    (m) =>
      m.id !== id &&
      m.track === n.track &&
      m.voice === n.voice &&
      m.pitch === pitch &&
      m.start + m.duration > n.start &&
      m.start + m.offset < n.start + duration
  )
  if (incoming || collision) throw invalid()
  const bars = score.bars.slice()
  bars[index] = {
    ...bar,
    notes: bar.notes.map((m) =>
      m.id !== id
        ? m
        : {
            ...m,
            pitch,
            duration,
            locked: true,
            confidence: null,
            alternatives: pitch !== n.pitch ? [] : m.alternatives,
          }
    ),
  }
  return { ...score, bars }
}
