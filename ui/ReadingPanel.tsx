import { useEffect, useRef, useState } from 'react'
import type { EnsembleContext } from './Ensemble'
import { lengthOf, type EnsembleScore } from './ensembleTypes'
import { json, send } from './model'
import { Passage } from './Passage'
import { barAt, openingPulses, pulses } from './passageTiming'
import { EnsembleSheet } from './EnsembleSheet'

type Preview = { score: EnsembleScore; attacks: number; splits: number; downbeat: number }
const rates = { half: 0.5, same: 1, double: 2 }

export function WrittenComparison({
  ctx,
  alternative,
}: {
  ctx: EnsembleContext
  alternative: EnsembleScore
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [staff, select] = useState(ctx.track.id)
  const [seconds, seek] = useState(ctx.score.bars[ctx.index].start)
  const positions = [ctx.score, alternative].map((p) => barAt(p, seconds))
  function page(p: EnsembleScore, index: number, label: string) {
    const bar = p.bars[index]
    const track = p.tracks.find((t) => t.id === staff)
    return (
      <section>
        <div className="ens-stack">
          <h3>
            {label} · bar {index + 1} of {p.bars.length}
          </h3>
          <small>
            {bar.start.toFixed(3)}–{bar.end.toFixed(3)} s · {bar.meter} · ♩ = {+bar.bpm.toFixed(2)}
          </small>
          <button
            type="button"
            className="link end"
            disabled={!index}
            onClick={() => seek(p.bars[index - 1].start)}
          >
            Previous
          </button>
          <button
            type="button"
            className="link"
            disabled={index + 1 === p.bars.length}
            onClick={() => seek(p.bars[index + 1].start)}
          >
            Next
          </button>
        </div>
        {track ? (
          <div className="ens-reading-sheet">
            <div inert>
              <EnsembleSheet
                tracks={[track]}
                bar={bar}
                current={track.id}
                select={() => {}}
                highlight={false}
              />
            </div>
          </div>
        ) : (
          <small>This staff is absent from the stored version.</small>
        )}
      </section>
    )
  }
  return (
    <>
      <button
        type="button"
        className="outlined"
        onClick={() => {
          select(ctx.track.id)
          seek(ctx.score.bars[ctx.index].start)
          dialog.current?.showModal()
        }}
      >
        Compare notation
      </button>
      <dialog ref={dialog} className="ens-reading-dialog" aria-label="Compare written parts">
        <div className="ens-stack">
          <label>
            Staff to compare
            <select value={staff} onChange={(e) => select(e.target.value)}>
              {ctx.score.tracks.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
          <small>Both parts follow the same recording time.</small>
          <button type="button" className="outlined end" onClick={() => dialog.current?.close()}>
            Close
          </button>
        </div>
        {page(ctx.score, positions[0], 'Current')}
        {page(alternative, positions[1], 'Alternative')}
      </dialog>
    </>
  )
}

export function DraftHistory({
  ctx,
  pending,
  compareOnly = false,
}: {
  ctx: EnsembleContext
  pending?: boolean
  compareOnly?: boolean
}) {
  const { score } = ctx
  const [draft, setDraft] = useState<EnsembleScore>()
  const [error, fail] = useState('')
  const active = useRef<AbortController | null>(null)
  useEffect(() => {
    setDraft(undefined)
    fail('')
    return () => active.current?.abort()
  }, [score])
  async function load(which: string) {
    active.current?.abort()
    const ctrl = new AbortController()
    active.current = ctrl
    setDraft(undefined)
    fail('')
    try {
      const old = await json<EnsembleScore>('ensemble/draft/' + score.id + '/' + which, {
        signal: ctrl.signal,
        cache: 'no-store',
      })
      if (ctrl.signal.aborted) return
      if (old.revision !== ctx.revision) throw Error('This score changed elsewhere. Reopen before restoring.')
      setDraft(old)
    } catch (e) {
      if (!ctrl.signal.aborted) fail((e as Error).message)
    }
  }
  return (
    <details
      className="ens-reading"
      onToggle={(e) => {
        if (!e.currentTarget.open) {
          active.current?.abort()
          setDraft(undefined)
        }
      }}
    >
      <summary>{compareOnly ? 'Compare saved drafts' : 'Compare & restore drafts'}</summary>
      <div className="ens-reading">
        <small>
          {score.captured
            ? 'First draft uses the original import.'
            : 'First draft uses the earliest saved snapshot available.'}{' '}
          Previous save goes back one save.
        </small>
        <div className="ens-stack">
          <button type="button" className="outlined" onClick={() => void load('first')}>
            First draft
          </button>
          <button type="button" className="outlined" onClick={() => void load('previous')}>
            Previous save
          </button>
        </div>
        {error && <small role="alert">{error}</small>}
        {draft && (
          <>
            <small>
              {draft.title} · {draft.bars.length} bars · {draft.bars[0].meter} · ♩ ={' '}
              {+draft.bars[0].bpm.toFixed(2)}
            </small>
            <Passage ctx={ctx} alternative={draft} label="Stored" pulse />
            <WrittenComparison ctx={ctx} alternative={draft} />
            {!compareOnly && (
              <>
                <small>Restore replaces all current edits. You can undo before saving.</small>
                <button
                  type="button"
                  className="outlined"
                  disabled={pending}
                  onClick={() => ctx.replace(draft)}
                >
                  Restore this draft
                </button>
              </>
            )}
          </>
        )}
      </div>
    </details>
  )
}

export function ReadingPanel({ ctx, pending }: { ctx: EnsembleContext; pending: boolean }) {
  const { score, index } = ctx
  const first = score.bars[0]
  const here = score.bars[index]
  const [rate, setRate] = useState<keyof typeof rates>('same')
  const [meter, setMeter] = useState(first.meter)
  const [pickup, setPickup] = useState('0')
  const [result, show] = useState<Preview>()
  const [error, fail] = useState('')
  const [busy, loading] = useState(false)
  const active = useRef<AbortController | null>(null)
  function reset() {
    active.current?.abort()
    loading(false)
    show(undefined)
    fail('')
  }
  useEffect(() => {
    reset()
    setRate('same')
    setMeter(first.meter)
    setPickup('0')
    return () => active.current?.abort()
  }, [score])
  const options = openingPulses(score, rates[rate], meter)
  const protectedIndex = score.bars.findIndex((bar) => bar.protected)
  const unchanged = rate === 'same' && Number(pickup) === 0 && score.bars.every((b) => b.meter === meter)
  async function preview() {
    reset()
    const ctrl = new AbortController()
    active.current = ctrl
    loading(true)
    try {
      const next = await json<Preview>('ensemble/reading', {
        ...send({ score, rate, meter, pickup: Number(pickup) }),
        signal: ctrl.signal,
      })
      if (!ctrl.signal.aborted) show(next)
    } catch (e) {
      if (!ctrl.signal.aborted) fail((e as Error).message)
    } finally {
      if (!ctrl.signal.aborted) loading(false)
    }
  }
  return (
    <section className="ens-reading" aria-label="Pulse and downbeat">
      <h2>Pulse &amp; downbeat</h2>
      <small>
        Bar {index + 1} · {here.meter} · ♩ = {+here.bpm.toFixed(2)} written
        <br />
        Downbeat {here.start.toFixed(3)} s ·{' '}
        {+((60 * lengthOf(here.meter)) / (here.end - here.start)).toFixed(2)} BPM in playback
      </small>
      <small>
        Pulse times ·{' '}
        {pulses(here)
          .map((p) => +p.at.toFixed(3))
          .join(' · ')}{' '}
        s
      </small>
      <Passage ctx={ctx} pulse alternative={result?.score} />
      <form
        className="ens-rhythm ens-reading"
        onChange={reset}
        onSubmit={(e) => {
          e.preventDefault()
          void preview()
        }}
      >
        <div className="ens-row">
          <label>
            Written pulse
            <select value={rate} onChange={(e) => setRate(e.target.value as keyof typeof rates)}>
              <option value="half">½ · Half</option>
              <option value="same">1 · Same</option>
              <option value="double">2 · Double</option>
            </select>
          </label>
          <label>
            New meter
            <input
              list="ensemble-meters"
              value={meter}
              required
              maxLength={5}
              onChange={(e) => setMeter(e.target.value)}
            />
          </label>
        </div>
        <label>
          Downbeat at opening pulse · s
          <select
            value={options.some((o) => o.pickup === Number(pickup)) ? Number(pickup) : ''}
            onChange={(e) => setPickup(e.target.value)}
          >
            <option value="" disabled>
              Custom pickup
            </option>
            {options.map((o) => (
              <option key={o.pickup} value={o.pickup}>
                {o.seconds.toFixed(3)} s · {o.pickup ? o.pickup + ' ♩ pickup' : 'Score start'}
              </option>
            ))}
          </select>
        </label>
        <label>
          Pickup before downbeat · new quarters
          <input
            type="number"
            min="0"
            step="0.125"
            max="127.875"
            value={pickup}
            required
            onChange={(e) => setPickup(e.target.value)}
          />
        </label>
        <small>
          Whole score · starts at ♩ = {+(first.bpm * rates[rate]).toFixed(2)}. A pickup moves the first full
          downbeat later. Short edge bars keep all the music.
        </small>
        {protectedIndex >= 0 && (
          <small>
            Bar {protectedIndex + 1} is protected. Remove protection in Fix passage before changing the pulse.
          </small>
        )}
        {busy ? (
          <button type="button" className="outlined" onClick={reset}>
            Cancel preview
          </button>
        ) : (
          <button type="submit" className="outlined" disabled={protectedIndex >= 0 || unchanged || !!result}>
            Preview reading
          </button>
        )}
      </form>
      {error && <small role="alert">{error}</small>}
      {result && (
        <>
          <small role="status">
            {result.score.bars.length} bars · marked downbeat {result.downbeat.toFixed(3)} s<br />
            {result.attacks} attacks and releases verified · {result.splits} new ties
          </small>
          <WrittenComparison ctx={ctx} alternative={result.score} />
          {pending && <small>Finish pending meter or harmony edits before applying.</small>}
          <div className="ens-row">
            <button type="button" className="outlined" onClick={reset}>
              Discard
            </button>
            <button
              type="button"
              className="primary"
              disabled={pending || protectedIndex >= 0}
              onClick={() => ctx.replace(result.score)}
            >
              Apply reading
            </button>
          </div>
          <small>Undo restores this score. Save when ready.</small>
        </>
      )}
      <DraftHistory ctx={ctx} pending={pending} />
      <hr />
    </section>
  )
}
