import { useLayoutEffect, useRef, useState } from 'react'
import type { EnsembleContext } from './Ensemble'
import { pitchName } from './EnsembleSheet'
import { lengthOf, type EnsembleScore, type EnsembleNote } from './ensembleTypes'
import { json, send } from './model'
import './phraseAssist.css'

type Entry = { bar: number; note: EnsembleNote }
type Group = { reason: string; remove: string[]; add: Entry[] }
type Result = { summary: string; groups: Group[] }

function validate(result: Result, score: EnsembleScore, index: number, count: number) {
  const invalid = () => {
    throw Error('These edits do not match the selected phrase. No changes applied.')
  }
  if (typeof result.summary !== 'string' || !Array.isArray(result.groups)) invalid()
  const tracks = new Set(
    score.tracks.filter((t) => t.family !== 'drums' && t.clef !== 'percussion').map((t) => t.id)
  )
  const ids = new Set<string>()
  const editable = new Set<string>()
  score.bars.forEach((b, i) =>
    b.notes.forEach((n) => {
      ids.add(n.id)
      if (i >= index && i < index + count && !n.locked && tracks.has(n.track)) editable.add(n.id)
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

function merge(score: EnsembleScore, index: number, count: number, groups: Group[]) {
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

function operation(group: Group) {
  if (!group.remove.length) return 'Insert'
  if (!group.add.length) return 'Delete'
  if (group.remove.length === 1 && group.add.length > 1) return 'Split'
  if (group.remove.length > 1 && group.add.length === 1) return 'Merge'
  return 'Replace'
}

export function PhraseAssist({ ctx }: { ctx: EnsembleContext }) {
  const { score, index, update } = ctx
  const [size, setSize] = useState(1)
  const limit = Math.min(8, score.bars.length - index)
  const count = Math.min(size, limit)
  const seconds = score.bars[index + count - 1].end - score.bars[index].start
  const [consent, allow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, fail] = useState('')
  const [chosen, choose] = useState<number[]>([])
  const [answer, show] = useState<{ score: EnsembleScore; index: number; count: number; result: Result }>()
  const [applied, setApplied] = useState<EnsembleScore>()
  const request = useRef<AbortController | null>(null)
  const report =
    answer?.score === score && answer.index === index && answer.count === count ? answer.result : undefined
  useLayoutEffect(() => {
    allow(false)
    setBusy(false)
    show(undefined)
    choose([])
    fail('')
    return () => request.current?.abort()
  }, [score, index, count])
  async function ask() {
    if (busy || !consent || seconds > 30 || !score.audio) return
    const controller = new AbortController()
    request.current = controller
    allow(false)
    setBusy(true)
    show(undefined)
    setApplied(undefined)
    choose([])
    fail('')
    const body = send({ score, index, count })
    try {
      const result = await json<Result>('ensemble/phrases', {
        ...body,
        headers: { ...body.headers, 'x-scora-review': '1' },
        signal: controller.signal,
      })
      if (controller.signal.aborted) return
      validate(result, score, index, count)
      show({ score, index, count, result })
    } catch (e) {
      if (!controller.signal.aborted) fail((e as Error).message)
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }
  function accept() {
    if (!report || !chosen.length) return
    try {
      const next = merge(
        score,
        index,
        count,
        report.groups.filter((_, i) => chosen.includes(i))
      )
      update(next)
      setApplied(next)
    } catch (e) {
      fail((e as Error).message)
    }
  }
  const names = new Map(score.tracks.map((t) => [t.id, t.name]))
  const notes = new Map(
    score.bars
      .slice(index, index + count)
      .flatMap((b, i) => b.notes.map((note) => [note.id, { bar: index + i, note }] as const))
  )
  function line({ bar, note: n }: Entry) {
    const q = (x: number) => +x.toFixed(5)
    return [
      'Bar ' + (bar + 1),
      names.get(n.track),
      'voice ' + n.voice,
      pitchName(n.pitch) + (n.cents ? ' (' + n.cents + '¢)' : ''),
      q(n.start) + ' + ' + q(n.duration),
      n.offset ? 'offset ' + q(n.offset) : '',
      n.tie ? 'tied' : '',
      n.lyric,
      n.technique,
    ]
      .filter(Boolean)
      .join(' · ')
  }
  return (
    <section className="ens-phrase" aria-label="Phrase review">
      <h3>Phrase review</h3>
      <small>
        Ask GPT-6.3 Astra Ultra to check missing, extra or divided notes across up to 8 bars and 30 seconds.
        Pinned notes stay in place.
      </small>
      <label>
        Phrase length
        <select
          aria-label="Phrase length"
          disabled={busy}
          value={count}
          onChange={(e) => setSize(Number(e.target.value))}
        >
          {Array.from({ length: limit }, (_, i) => (
            <option key={i} value={i + 1}>
              {i ? 'Bars ' + (index + 1) + '–' + (index + i + 1) : 'Bar ' + (index + 1)} ·{' '}
              {(score.bars[index + i].end - score.bars[index].start).toFixed(1)} s
            </option>
          ))}
        </select>
      </label>
      {seconds > 30 ? (
        <small>Choose a shorter phrase within 30 seconds.</small>
      ) : busy ? (
        <>
          <small role="status">Reviewing phrase…</small>
          <button
            className="outlined"
            onClick={() => {
              request.current?.abort()
              setBusy(false)
              fail('Stopped waiting. The phrase may already have been sent.')
            }}
          >
            Cancel phrase review
          </button>
        </>
      ) : (
        <>
          <label className="ens-check">
            <input type="checkbox" checked={consent} onChange={(e) => allow(e.target.checked)} />
            Share this phrase’s audio, notation and instrument context via Codex
          </label>
          <button className="outlined" disabled={!consent} onClick={ask}>
            Send phrase for review
          </button>
        </>
      )}
      {error && <p role="alert">{error}</p>}
      {applied === score && (
        <small role="status">
          Applied the selected edits and pinned new notes. Undo restores the entire phrase.
        </small>
      )}
      {report && (
        <>
          <p>{report.summary}</p>
          {!report.groups.length ? (
            <small>No phrase edits proposed.</small>
          ) : (
            <>
              <small>
                Before and after · Start + duration in quarter notes. Each selected group applies together.
              </small>
              {report.groups.map((g, i) => (
                <label className="ens-diff" key={i}>
                  <span>
                    <input
                      type="checkbox"
                      aria-label={'Select phrase edit ' + (i + 1)}
                      checked={chosen.includes(i)}
                      onChange={(e) => {
                        fail('')
                        choose(e.target.checked ? [...chosen, i] : chosen.filter((j) => j !== i))
                      }}
                    />{' '}
                    {operation(g)} · {i + 1}
                  </span>
                  {g.remove.map((id) => (
                    <del key={id}>− {line(notes.get(id)!)}</del>
                  ))}
                  {g.add.map((entry) => (
                    <strong key={entry.note.id}>+ {line(entry)}</strong>
                  ))}
                  <small>{g.reason}</small>
                </label>
              ))}
              <button className="primary" disabled={!chosen.length} onClick={accept}>
                Apply phrase edits ({chosen.length})
              </button>
              <small>Unselected groups are discarded when you apply.</small>
            </>
          )}
        </>
      )}
    </section>
  )
}
