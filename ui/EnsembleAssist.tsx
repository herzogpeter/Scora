import { useEffect, useMemo, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, Sparkles } from 'lucide-react'
import { json, send } from './model'
import { lengthOf, type EnsembleNote, type EnsembleScore, type Track } from './ensembleTypes'
import type { EnsembleContext } from './Ensemble'
import { pitchName } from './EnsembleSheet'
import { Revisit } from './AstraDesk'
import { LocalRevision } from './LocalRevision'
import './ensembleAssist.css'

type Suggestion = Pick<EnsembleNote, 'id' | 'pitch' | 'track' | 'start' | 'duration'> & { reason: string }
type Result = { summary: string; suggestions: Suggestion[] }
const pitched = (t: Track) => t.family !== 'drums' && t.clef !== 'percussion'
const value = (q: number) => +q.toFixed(5)
const confidence = (n: EnsembleNote) => (100 * n.confidence!).toFixed(1) + '%'

function targets(score: EnsembleScore) {
  const rank = new Map(score.tracks.filter(pitched).map((t, i) => [t.id, i]))
  return score.bars.flatMap((bar, b) =>
    bar.notes
      .filter(
        (n) => !bar.protected && rank.has(n.track) && !n.locked && n.confidence != null && n.confidence < 0.65
      )
      .sort((a, z) => a.start - z.start || rank.get(a.track)! - rank.get(z.track)! || a.pitch - z.pitch)
      .map((note) => ({ note, b }))
  )
}
function validate(result: Result, low: EnsembleNote[], score: EnsembleScore, index: number) {
  const ids = new Set(low.map((n) => n.id))
  const allowed = new Set(score.tracks.filter(pitched).map((t) => t.id))
  if (
    typeof result.summary !== 'string' ||
    !Array.isArray(result.suggestions) ||
    result.suggestions.some(
      (s) =>
        !ids.delete(s.id) ||
        !allowed.has(s.track) ||
        !Number.isInteger(s.pitch) ||
        s.pitch < 0 ||
        s.pitch > 127 ||
        !Number.isFinite(s.start) ||
        s.start < 0 ||
        !Number.isFinite(s.duration) ||
        s.duration <= 0 ||
        s.start + s.duration > lengthOf(score.bars[index].meter) + 1e-6 ||
        typeof s.reason !== 'string'
    )
  )
    throw Error('This response did not match the requested bar. No changes applied.')
}
export function EnsembleAssist({ ctx }: { ctx: EnsembleContext }) {
  const { score, index, go, select, note, update } = ctx
  const all = useMemo(() => targets(score), [score])
  const here = all.filter((v) => v.b === index).map((v) => v.note)
  const selected = all.findIndex((v) => v.note.id === note?.id)
  const [consent, allow] = useState(false)
  const [busy, setBusy] = useState(false),
    [error, fail] = useState('')
  const [answer, show] = useState<{ score: EnsembleScore; index: number; result: Result }>()
  const [chosen, choose] = useState<string[]>([])
  const [confirmation, message] = useState<{ score: EnsembleScore; index: number; text: string }>()
  const request = useRef<AbortController | null>(null)
  const report = answer?.score === score && answer.index === index ? answer.result : undefined
  const names = new Map(score.tracks.map((t) => [t.id, t.name]))
  const tooMany = score.bars[index].notes.length > 512
  const canAsk = score.audio && here.length > 0 && !tooMany
  useEffect(() => {
    allow(false)
    setBusy(false)
    show(undefined)
    choose([])
    fail('')
    return () => request.current?.abort()
  }, [score, index])

  function visit(dir: number) {
    if (!all.length) return
    const near = dir > 0 ? all.findIndex((v) => v.b >= index) : all.findLastIndex((v) => v.b <= index)
    const at =
      selected === -1
        ? near === -1
          ? dir > 0
            ? 0
            : all.length - 1
          : near
        : (selected + dir + all.length) % all.length
    const next = all[at]
    go(next.b)
    select(next.note.track, next.note.id)
  }
  async function review() {
    if (!consent || busy || !canAsk) return
    const controller = new AbortController()
    request.current = controller
    show(undefined)
    fail('')
    setBusy(true)
    allow(false)
    choose([])
    message(undefined)
    const body = send({ score, index })
    try {
      const result = await json<Result>('ensemble/review', {
        ...body,
        headers: { ...body.headers, 'x-scora-review': '1' },
        signal: controller.signal,
      })
      if (controller.signal.aborted) return
      validate(result, here, score, index)
      show({ score, index, result })
    } catch (e) {
      if (!controller.signal.aborted) fail((e as Error).message)
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }
  function accept() {
    if (!report || !chosen.length) return
    const edits = new Map(report.suggestions.filter((s) => chosen.includes(s.id)).map((s) => [s.id, s]))
    const bars = score.bars.slice(),
      bar = bars[index]
    const notes = bar.notes.map((n) => {
      const s = edits.get(n.id)
      return s
        ? {
            ...n,
            pitch: s.pitch,
            track: s.track,
            start: s.start,
            duration: s.duration,
            offset: 0,
            string: null,
            fret: null,
            locked: true,
            confidence: null,
          }
        : n
    })
    if (
      notes.some(
        (n) =>
          edits.has(n.id) &&
          notes.some(
            (m) =>
              m.id !== n.id &&
              m.track === n.track &&
              n.voice === m.voice &&
              Math.abs(n.start - m.start) < 1e-6 &&
              n.pitch === m.pitch &&
              n.cents === m.cents
          )
      )
    ) {
      fail('This selection duplicates an existing attack. Check related staff transfers or edit by hand.')
      return
    }
    bars[index] = { ...bar, notes }
    const next = { ...score, bars }
    update(next)
    message({
      score: next,
      index,
      text: 'Applied ' + edits.size + ' and pinned the edits. Undo restores this group.',
    })
  }
  function line(n: Suggestion | EnsembleNote) {
    return (
      names.get(n.track) +
      ' · ' +
      pitchName(n.pitch) +
      ' · ' +
      value(n.start) +
      ' + ' +
      value(n.duration) +
      ('offset' in n && n.offset ? ' · offset ' + value(n.offset) : '')
    )
  }
  return (
    <div className="ens-assist">
      {score.audio && <LocalRevision ctx={ctx} />}
      {score.audio && <Revisit ctx={ctx} />}
      <h2>
        Below 65%
        <small className="end">
          {selected >= 0 ? selected + 1 + ' / ' : ''}
          {all.length} notes
        </small>
      </h2>
      <div className="ens-row">
        <button
          aria-label="Previous low-confidence note"
          className="outlined"
          disabled={!all.length}
          onClick={() => visit(-1)}
        >
          <ChevronLeft />
          Previous
        </button>
        <button
          aria-label="Next low-confidence note"
          className="outlined"
          disabled={!all.length}
          onClick={() => visit(1)}
        >
          Next
          <ChevronRight />
        </button>
      </div>
      <small>Unpinned pitched estimates only. Open Notes to edit the selection.</small>
      <h3>
        Bar {index + 1} · {here.length} to check
      </h3>
      {here.length > 0 && (
        <div className="ens-event-list">
          {here.map((n) => (
            <button
              key={n.id}
              className="ens-entry"
              aria-pressed={n.id === note?.id}
              onClick={() => select(n.track, n.id)}
            >
              <span>
                {names.get(n.track)} · {pitchName(n.pitch)} · {value(n.start)}
              </span>
              <small className="end">{confidence(n)}</small>
            </button>
          ))}
        </div>
      )}
      <hr />
      <h2>
        <Sparkles size={16} />
        GPT-6.3 Astra · Ultra
      </h2>
      {!score.audio ? (
        <small>Review requires a linked recording.</small>
      ) : tooMany ? (
        <small>Choose a bar containing at most 512 notes for external review.</small>
      ) : !here.length ? (
        <small>No eligible estimates in this bar.</small>
      ) : (
        <>
          <small>
            Optional second opinion via signed-in Codex. Only this bar’s audio, notation and related
            instrument context go to the model.
          </small>
          {busy ? (
            <>
              <small role="status">Reviewing bar {index + 1}…</small>
              <button
                className="outlined"
                onClick={() => {
                  request.current?.abort()
                  setBusy(false)
                  fail('Stopped waiting for this review. The recording excerpt may already have been sent.')
                }}
              >
                Cancel review
              </button>
            </>
          ) : (
            <>
              <label className="ens-check">
                <input type="checkbox" checked={consent} onChange={(e) => allow(e.target.checked)} />
                Include bar {index + 1} audio and notation
              </label>
              <button className="outlined" disabled={!consent} onClick={review}>
                Send bar for review
              </button>
            </>
          )}
        </>
      )}
      {error && <p role="alert">{error}</p>}
      {confirmation?.score === score && confirmation.index === index && (
        <small role="status">{confirmation.text}</small>
      )}
      {report && (
        <>
          <p>{report.summary}</p>
          {!report.suggestions.length ? (
            <small>No changes proposed.</small>
          ) : (
            <>
              <small>
                Current → proposed · Start + duration in quarter notes. Applying resets onset offsets and
                fingering for the selected notes.
              </small>
              {report.suggestions.map((s) => {
                const n = here.find((n) => n.id === s.id)!
                return (
                  <label className="ens-diff" key={s.id}>
                    <span>
                      <input
                        type="checkbox"
                        checked={chosen.includes(s.id)}
                        onChange={(e) => {
                          fail('')
                          choose(e.target.checked ? [...chosen, s.id] : chosen.filter((id) => id !== s.id))
                        }}
                      />{' '}
                      {line(n)}
                    </span>
                    <strong>→ {line(s)}</strong>
                    <small>{s.reason}</small>
                  </label>
                )
              })}
              <button className="primary" disabled={!chosen.length} onClick={accept}>
                Apply selected ({chosen.length})
              </button>
              <small>Unchecked proposals stay out of the score. The preview closes after applying.</small>
            </>
          )}
        </>
      )}
      {score.audio && ctx.fix && (
        <button className="outlined" onClick={() => ctx.fix?.({ index, count: 1, action: 'review' })}>
          Phrase review
        </button>
      )}
    </div>
  )
}
