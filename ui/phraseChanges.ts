import { lengthOf, type EnsembleScore, type EnsembleNote } from './ensembleTypes'

export type Focus = 'full' | 'instruments' | 'rhythm' | 'missed notes' | 'releases'
export type Action = 'review' | 'fresh' | 'protect' | 'versions'
export type Selection = { index: number; count: number; action: Action; focus?: Focus; result?: Result }
export type Overlay = { score: EnsembleScore; markers: Map<string, 'added' | 'removed'> }
type Entry = { bar: number; note: EnsembleNote }
type Group = { reason: string; remove: string[]; add: Entry[] }
export type Result = { summary: string; groups: Group[] }

export function validate(result: Result, score: EnsembleScore, index: number, count: number) {
  const invalid = () => {
    throw Error('These edits do not match the selected phrase. No changes applied.')
  }
  if (
    !Number.isInteger(index) ||
    !Number.isInteger(count) ||
    index < 0 ||
    count < 1 ||
    count > 8 ||
    index + count > score.bars.length
  )
    invalid()
  if (typeof result.summary !== 'string' || !Array.isArray(result.groups)) invalid()
  const tracks = new Set(
    score.tracks.filter((t) => t.family !== 'drums' && t.clef !== 'percussion').map((t) => t.id)
  )
  const ids = new Set<string>()
  const editable = new Set<string>()
  score.bars.forEach((b, i) =>
    b.notes.forEach((n) => {
      ids.add(n.id)
      if (
        i >= index &&
        i < index + count &&
        !b.protected &&
        !n.locked &&
        !n.tie &&
        !n.lyric &&
        tracks.has(n.track)
      )
        editable.add(n.id)
    })
  )
  for (const group of result.groups) {
    if (
      typeof group.reason !== 'string' ||
      !Array.isArray(group.remove) ||
      !Array.isArray(group.add) ||
      (!group.remove.length && !group.add.length) ||
      group.remove.some((id) => !editable.delete(id))
    )
      invalid()
    for (const { bar, note: n } of group.add) {
      if (
        !Number.isInteger(bar) ||
        bar < index ||
        bar >= index + count ||
        score.bars[bar].protected ||
        !tracks.has(n.track) ||
        typeof n.id !== 'string' ||
        !n.id ||
        ids.has(n.id) ||
        n.locked !== true ||
        n.confidence !== null ||
        !Number.isInteger(n.pitch) ||
        n.pitch < 0 ||
        n.pitch > 127 ||
        !Number.isInteger(n.voice) ||
        n.voice < 1 ||
        n.voice > 128 ||
        !Number.isFinite(n.start) ||
        n.start < 0 ||
        !Number.isFinite(n.duration) ||
        n.duration <= 0 ||
        n.start + n.duration > lengthOf(score.bars[bar].meter) + 1e-6 ||
        !Number.isFinite(n.offset) ||
        n.start + n.offset < -1e-6 ||
        n.offset >= n.duration ||
        !Number.isFinite(n.cents)
      )
        invalid()
      ids.add(n.id)
    }
  }
}

export function merge(score: EnsembleScore, index: number, count: number, groups: Group[]) {
  const remove = new Set(groups.flatMap((g) => g.remove))
  const bars = score.bars.slice()
  for (let i = index; i < index + count; i++)
    bars[i] = { ...bars[i], notes: bars[i].notes.filter((n) => !remove.has(n.id)) }
  for (const { bar, note: n } of groups.flatMap((g) => g.add)) {
    const notes = bars[bar].notes
    if (
      notes.some(
        (m) =>
          m.track === n.track &&
          m.voice === n.voice &&
          m.pitch === n.pitch &&
          m.cents === n.cents &&
          Math.abs(m.start - n.start) < 1e-6
      )
    )
      throw Error('This selection duplicates an attack. Check related proposals or edit by hand.')
    notes.push(n)
  }
  return { ...score, bars }
}

export function operation(group: Group) {
  if (!group.remove.length) return 'Insert'
  if (!group.add.length) return 'Delete'
  if (group.remove.length === 1 && group.add.length > 1) return 'Split'
  if (group.remove.length > 1 && group.add.length === 1) return 'Merge'
  return 'Replace'
}
