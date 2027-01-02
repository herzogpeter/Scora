import { useEffect, useMemo, useRef, useState } from 'react'
import type { EnsembleContext } from './Ensemble'
import { pitchName } from './EnsembleSheet'
import { json, send } from './model'
import { Passage } from './Passage'
import type { Performance } from './passageAudio'
import { revise, type Change } from './revision'
import { DraftHistory } from './ReadingPanel'

type Difference = [string, number, number, number, number]
type Target = { bar: number; id: string | null }
type Comparison = { current: Difference[]; targets: Target[]; other: Difference[]; render: Performance }

export function LocalRevision({ ctx }: { ctx: EnsembleContext }) {
  const { score, index } = ctx
  const [span, setSpan] = useState(1)
  const count = Math.min(span, score.bars.length - index)
  const allProtected = score.bars.slice(index, index + count).every((bar) => bar.protected)
  const [applied, confirm] = useState<EnsembleContext['score']>()
  // Invalidate the entire response synchronously during a score change.
  // A note can be removed by Undo before the cleanup effect gets to run.
  const [result, show] = useState<{
    score: typeof score
    index: number
    count: number
    changes?: Change[]
    comparison?: Comparison
  }>()
  const current =
    result?.score === score && result.index === index && result.count === count ? result : undefined
  const changes = current?.changes
  const other = current?.comparison
  const [pick, choose] = useState(0)
  const [label, setLabel] = useState('Second')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const active = useRef<AbortController | null>(null)
  const names = new Map(score.tracks.map((t) => [t.id, t.name]))
  const change = changes?.[pick]
  const note = change && score.bars[change.bar]?.notes.find((n) => n.id === change.id)
  const next = useMemo(() => {
    if (!change) return
    try {
      return revise(score, index, count, change)
    } catch {
      return
    }
  }, [score, index, count, change])
  function reset() {
    active.current?.abort()
    show(undefined)
    choose(0)
    fail('')
    wait(false)
  }
  useEffect(() => {
    reset()
    return () => active.current?.abort()
  }, [score, index, count])
  async function check(file?: File | 'raw') {
    reset()
    const ctrl = new AbortController()
    active.current = ctrl
    wait(true)
    try {
      const body = { score, index, count }
      if (file === 'raw') {
        setLabel('Raw')
        const answer = await json<Comparison>('ensemble/raw-draft', { ...send(body), signal: ctrl.signal })
        if (!ctrl.signal.aborted) show({ ...body, comparison: answer })
      } else if (file) {
        setLabel('Second')
        if (file.size > 12 * 1024 * 1024) throw Error('Choose a Score JSON file up to 12 MiB.')
        const text = await file.text()
        if (ctrl.signal.aborted) return
        const data = JSON.parse(text)
        if (data?.version !== 2) throw Error('Choose an Ensemble v2 Score JSON file.')
        const answer = await json<Comparison>('ensemble/second-draft', {
          ...send({ ...body, other: data }),
          signal: ctrl.signal,
        })
        if (!ctrl.signal.aborted) show({ ...body, comparison: answer })
      } else {
        const answer = await json<Change[]>('ensemble/listen-again', {
          ...send(body),
          signal: ctrl.signal,
        })
        if (!ctrl.signal.aborted) show({ ...body, changes: answer })
      }
    } catch (e) {
      if (!ctrl.signal.aborted) fail(e instanceof SyntaxError ? 'Invalid Score JSON.' : (e as Error).message)
    } finally {
      if (!ctrl.signal.aborted) wait(false)
    }
  }

  function differences(name: string, rows: Difference[], targets?: Target[]) {
    return (
      <details>
        <summary>
          {name} · {rows.length} unmatched
        </summary>
        <div className="ens-reading">
          {rows.map(([staff, pitch, cents, a, z], i) => {
            const target = targets?.[i]
            const info = (
              <small>
                {names.get(staff)} · {pitchName(pitch)} {cents !== 0 && cents + ' cents'} · {a.toFixed(3)}–
                {z.toFixed(3)} s
              </small>
            )
            if (!target) return <div key={i}>{info}</div>
            const note = score.bars[target.bar]?.notes.find((n) => n.id === target.id)
            return (
              <button
                key={i}
                type="button"
                className="ens-cue"
                onClick={() => ctx.openNotes(target.bar, staff, target.id)}
              >
                {info}
                <strong>
                  {note
                    ? 'Inspect in Notes · bar ' +
                      (target.bar + 1) +
                      ' · voice ' +
                      note.voice +
                      (note.locked ? ' · pinned' : '')
                    : 'Check unisons in bar ' + (target.bar + 1) + ' · count differs'}
                </strong>
              </button>
            )
          })}
        </div>
      </details>
    )
  }
  return (
    <section className="ens-reading" aria-label="Local revision">
      <h2>Review locally</h2>
      {applied === score && <small role="status">Correction pinned. Undo restores the previous note.</small>}
      <label>
        Passage
        <select aria-label="Local passage" value={count} onChange={(e) => setSpan(Number(e.target.value))}>
          <option value={1}>Bar {index + 1}</option>
          {index + 1 < score.bars.length && (
            <option value={2}>
              Bars {index + 1}–{index + 2}
            </option>
          )}
        </select>
      </label>
      <small>Up to 12 seconds and 128 notes. Protected bars, pins, ties and marked notes stay fixed.</small>
      {!busy && (
        <>
          <button type="button" className="outlined" disabled={allProtected} onClick={() => void check()}>
            Listen again
          </button>
          {allProtected && <small>Remove protection in Fix passage to request corrections.</small>}
          {score.captured && (
            <button type="button" className="outlined" onClick={() => void check('raw')}>
              Compare raw detections
            </button>
          )}
          <details>
            <summary>Independent second draft</summary>
            <div className="ens-reading">
              <small>
                Choose another musician’s or tool’s Ensemble v2 Score JSON for the same take, staff IDs,
                tuning and time origin. Comparison only. Up to 12 MiB.
              </small>
              <input
                type="file"
                aria-label="Compare second draft"
                accept=".json,application/json"
                onChange={(e) => {
                  const file = e.target.files?.[0]
                  if (file) void check(file)
                  e.target.value = ''
                }}
              />
            </div>
          </details>
        </>
      )}
      {busy && <small role="status">Checking this passage on this computer…</small>}
      {error && <small role="alert">{error}</small>}
      {changes?.length === 0 && (
        <small role="status">
          No clear change on eligible notes. A dense mix or a quiet pitch can hide a difference.
        </small>
      )}
      {change && note && (
        <>
          <label>
            Proposal · {pick + 1} of {changes!.length}
            <select aria-label="Local proposal" value={pick} onChange={(e) => choose(Number(e.target.value))}>
              {changes!.map((c, i) => {
                const n = score.bars[c.bar].notes.find((n) => n.id === c.id)!
                return (
                  <option key={c.id} value={i}>
                    Bar {c.bar + 1} · {names.get(n.track)} · {pitchName(n.pitch)} at {+n.start.toFixed(3)} ♩
                  </option>
                )
              })}
            </select>
          </label>
          <strong>
            {pitchName(note.pitch)} · {+note.duration.toFixed(3)} ♩ → {pitchName(change.pitch)} ·{' '}
            {+change.duration.toFixed(3)} ♩
          </strong>
          <small>{change.reason} Another player may explain the sound.</small>
          {next ? (
            <>
              <Passage ctx={ctx} count={count} alternative={next} />
              <button
                type="button"
                className="primary"
                onClick={() => {
                  confirm(next)
                  ctx.update(next)
                  ctx.go(change.bar)
                  ctx.select(note.track, note.id)
                }}
              >
                Apply &amp; pin this note
              </button>
              <small>Undo restores the draft. Listen again after each correction.</small>
            </>
          ) : (
            <small role="alert">This change conflicts with another note. Check it in Notes.</small>
          )}
        </>
      )}
      {other && (
        <>
          <Passage ctx={ctx} performance={other.render} label={label} count={count} />
          {label === 'Raw' && (
            <small>
              Raw plays the saved detector output before release adjustments, rounding or bar splits.
            </small>
          )}
          <small>
            Compare staff, pitch, attack and release in recording seconds, including repeats. Check
            differences by ear before editing in Notes.
          </small>
          {differences('Draft', other.current, other.targets)}
          {differences(label, other.other)}
        </>
      )}
      {(busy || changes || other || error) && (
        <button type="button" className="outlined" onClick={reset}>
          {busy ? 'Cancel local review' : 'Close comparison'}
        </button>
      )}
      <DraftHistory ctx={ctx} />
      <hr />
    </section>
  )
}
