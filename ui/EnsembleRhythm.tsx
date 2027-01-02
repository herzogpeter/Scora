import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Plus, X } from 'lucide-react'
import type { EnsembleContext } from './Ensemble'
import { lengthOf, type EnsembleScore } from './ensembleTypes'
import { json, keys, send } from './model'
import { LaterAnchor, readClock } from './RecordingClock'
import { ReadingPanel } from './ReadingPanel'
import './ensembleRhythm.css'

type Clock = { first: number; bpm: number; meter: string }
function clockOf(score: EnsembleScore) {
  const { bpm, meter, start } = score.bars[0]
  return { bpm: String(bpm), meter, first: String(start) }
}
const meters = ['2/4', '3/4', '4/4', '5/4', '6/8', '7/8', '9/8', '12/8', '3/2', '2/2']
export function EnsembleRhythm({ ctx }: { ctx: EnsembleContext }) {
  const { score, index, update, warn } = ctx
  const bar = score.bars[index]
  const [first, from] = useState(index + 1),
    [last, to] = useState(index + 1)
  const [meter, meterTo] = useState(bar.meter),
    [bpm, tempo] = useState(String(bar.bpm))
  const [key, keyTo] = useState(bar.key),
    [swing, swingTo] = useState(bar.swing)
  const [section, caption] = useState(bar.section)
  const [chords, setChords] = useState(bar.chords)
  const [subdivision, divide] = useState(0),
    [strength, amount] = useState(1)
  const [busy, loading] = useState(false),
    [message, status] = useState('')
  const [fit, fitBeats] = useState(true)
  const [grid, setGrid] = useState(() => clockOf(score))
  const [choices, showChoices] = useState<Clock[]>()
  async function compareClocks() {
    if (busy) return
    const controller = new AbortController()
    active.current = controller
    loading(true)
    try {
      const result = await json<Clock[]>('ensemble/clocks/' + score.id, {
        method: 'POST',
        signal: controller.signal,
      })
      if (!controller.signal.aborted) showChoices(result)
    } catch (e) {
      if (!controller.signal.aborted) warn((e as Error).message)
    } finally {
      if (!controller.signal.aborted) loading(false)
    }
  }
  const active = useRef<AbortController | null>(null)
  useEffect(() => {
    setGrid(clockOf(score))
    meterTo(bar.meter)
    tempo(String(bar.bpm))
    keyTo(bar.key)
    swingTo(bar.swing)
    caption(bar.section)
    setChords(bar.chords)
    divide(0)
    loading(false)
    return () => active.current?.abort()
  }, [score, index])
  useEffect(() => {
    from(index + 1)
    to(index + 1)
  }, [index, score.bars.length, bar.start, bar.end])
  useEffect(() => {
    status('')
  }, [index])
  const single = first === last && first === index + 1
  const protectedIndex = score.bars.findIndex((b) => b.protected)
  const allProtected =
    protectedIndex >= 0 &&
    first > 0 &&
    first <= last &&
    score.bars.slice(first - 1, last).every((b) => b.protected)
  const manual = section !== bar.section || JSON.stringify(chords) !== JSON.stringify(bar.chords)
  const changed = {
    ...(meter !== bar.meter ? { meter } : {}),
    ...(Number(bpm) !== bar.bpm ? { bpm: Number(bpm) } : {}),
    ...(key !== bar.key ? { key } : {}),
    ...(swing !== bar.swing ? { swing } : {}),
    ...(subdivision && !allProtected ? { subdivision, strength } : {}),
    ...(single && section !== bar.section ? { section } : {}),
    ...(single && chords !== bar.chords ? { chords } : {}),
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const regrid = e.currentTarget.name === 'regrid'
    const infer = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('name') === 'infer'
    if (busy) return
    if (regrid && (manual || Object.keys(changed).length))
      return warn('Finish your pending rhythm changes before fitting the recording.')
    if (!single && manual) return warn('Apply your chord or section edits to the current bar first.')
    if (!regrid && first > last) return warn('Choose a range ending at or after the first bar.')
    if (infer && chords !== bar.chords) return warn('Apply manual chord edits before inferring chords.')
    loading(true)
    status('')
    const controller = new AbortController()
    active.current = controller
    try {
      const request = regrid
        ? { score, ...readClock(new FormData(e.currentTarget)), meter: grid.meter }
        : { score, first, last, ...changed, ...(infer ? { infer: true } : {}) }
      const next = await json<EnsembleScore>(regrid ? 'ensemble/regrid' : 'ensemble/arrange', {
        ...send(request),
        signal: controller.signal,
      })
      if (controller.signal.aborted) return
      update(next)
      if (regrid) {
        from(Math.min(index + 1, next.bars.length))
        to(Math.min(index + 1, next.bars.length))
        status('Beat grid updated · ' + next.bars.length + ' bars. Undo restores the previous grid.')
        return
      }
      status(first === last ? 'Applied to bar ' + first : 'Applied to bars ' + first + '–' + last)
    } catch (e) {
      if (!controller.signal.aborted) warn((e as Error).message)
    } finally {
      if (!controller.signal.aborted) loading(false)
    }
  }
  function add() {
    const end = lengthOf(meter)
    const start = chords.length ? Math.max(...chords.map((c) => c.start)) + 1 : 0
    setChords([...chords, { symbol: '', start: start < end ? start : 0 }])
  }
  return (
    <>
      <ReadingPanel ctx={ctx} pending={manual || !!Object.keys(changed).length || busy} />
      {score.audio && score.captured && (
        <details className="ens-regrid">
          <summary>Refit recording grid</summary>
          <form
            key={index}
            className="ens-rhythm"
            name="regrid"
            onSubmit={submit}
            onChange={() => status('')}
          >
            <fieldset disabled={busy}>
              <small>
                Rebuild the whole score from stored detections before editing or pinning notes. Undo restores
                the previous grid.
              </small>
              <button type="button" className="outlined" onClick={compareClocks}>
                Compare clocks
              </button>
              {choices?.map((c, i) => (
                <button
                  key={i}
                  type="button"
                  className="link"
                  onClick={() => setGrid({ bpm: String(c.bpm), first: String(c.first), meter: c.meter })}
                >
                  {c.meter} · {+c.bpm.toFixed(2)} BPM · {+c.first.toFixed(3)} s
                </button>
              ))}
              {choices?.length === 0 && <small>No alternative clocks detected.</small>}
              <label>
                Grid meter
                <input
                  type="text"
                  list="ensemble-meters"
                  maxLength={5}
                  required
                  value={grid.meter}
                  onChange={(e) => setGrid({ ...grid, meter: e.target.value })}
                />
              </label>
              <div className="ens-row">
                <label>
                  Grid tempo · BPM
                  <input
                    name="bpm"
                    type="number"
                    min={25}
                    max={240}
                    step="any"
                    value={grid.bpm}
                    onChange={(e) => setGrid({ ...grid, bpm: e.target.value })}
                    required
                  />
                </label>
                <label>
                  First start · s
                  <input
                    name="first"
                    type="number"
                    min={0}
                    max={1800}
                    step="any"
                    value={grid.first}
                    onChange={(e) => setGrid({ ...grid, first: e.target.value })}
                    required
                  />
                </label>
              </div>
              <label>
                Grid divisions per ♩
                <input name="subdivision" type="number" min={1} max={32} defaultValue={4} required />
              </label>
              <label className="ens-check">
                <input
                  type="checkbox"
                  name="align"
                  checked={fit}
                  onChange={(e) => fitBeats(e.target.checked)}
                />
                Align to recorded attacks
              </label>
              {fit && (
                <div className="ens-row">
                  <LaterAnchor />
                </div>
              )}
              {protectedIndex >= 0 && (
                <small>
                  Bar {protectedIndex + 1} is protected. Remove protection in Fix passage before refitting.
                </small>
              )}
              <button type="submit" className="outlined" disabled={protectedIndex >= 0}>
                Rebuild beat grid
              </button>
            </fieldset>
          </form>
        </details>
      )}
      {message && <small role="status">{message}</small>}
      <form className="ens-rhythm" onSubmit={submit} onChange={() => status('')}>
        <fieldset disabled={busy}>
          <h2>Meter &amp; harmony</h2>
          <div className="ens-row">
            <label>
              First bar
              <input
                required
                type="number"
                min={1}
                max={score.bars.length}
                value={first || ''}
                onChange={(e) => from(Number(e.target.value))}
              />
            </label>
            <label>
              Last bar
              <input
                required
                type="number"
                min={1}
                max={score.bars.length}
                value={last || ''}
                onChange={(e) => to(Number(e.target.value))}
              />
            </label>
          </div>
          <div className="ens-stack">
            <button
              type="button"
              className="link"
              onClick={() => {
                from(index + 1)
                to(index + 1)
              }}
            >
              Current bar
            </button>
            <button
              type="button"
              className="link end"
              onClick={() => {
                from(1)
                to(score.bars.length)
              }}
            >
              All bars
            </button>
          </div>
          <small>
            Only settings changed from bar {index + 1} apply to the selected range.
            {score.audio ? ' Recording boundaries stay fixed.' : ''}
          </small>
          <div className="ens-row">
            <label>
              Meter
              <input
                required
                value={meter}
                maxLength={5}
                onChange={(e) => meterTo(e.target.value)}
                list="ensemble-meters"
                placeholder="7/8"
              />
            </label>
            <datalist id="ensemble-meters">
              {meters.map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
            <label>
              Tempo · BPM
              <input
                required
                type="number"
                min={10}
                max={500}
                step="any"
                value={bpm}
                onChange={(e) => tempo(e.target.value)}
              />
            </label>
            <label>
              Key signature
              <select value={key} onChange={(e) => keyTo(e.target.value)}>
                {[...new Set([...keys, 'Cb major'])].map((k) => (
                  <option key={k}>{k}</option>
                ))}
              </select>
            </label>
            <label>
              Swing · %
              <input
                required
                type="number"
                min={50}
                max={75}
                step="any"
                defaultValue={+(100 * swing).toFixed(3)}
                key={bar.swing}
                onChange={(e) => swingTo(Number(e.target.value) / 100)}
              />
            </label>
          </div>
          <small>50% is straight. About 67% gives a long–short triplet feel.</small>
          <div className="ens-row">
            <label>
              Subdivisions per ♩
              <select
                disabled={allProtected}
                value={subdivision}
                onChange={(e) => divide(Number(e.target.value))}
              >
                <option value={0}>As written</option>
                {Array.from({ length: 32 }, (_, i) => i + 1).map((k) => (
                  <option key={k} value={k}>
                    {k}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Quantization
              <select
                disabled={allProtected || !subdivision}
                value={strength}
                onChange={(e) => amount(Number(e.target.value))}
              >
                <option value={0.35}>Light · 35%</option>
                <option value={1}>Full · 100%</option>
              </select>
            </label>
          </div>
          {protectedIndex >= 0 && <small>Quantization and chord estimates skip protected bars.</small>}
          {subdivision > 0 && !allProtected && (
            <small>
              Quantization skips pinned notes and both ends of ties. Unpin notes in the Notes tab to include
              them.
            </small>
          )}
          {single ? (
            <>
              <hr />
              <label>
                Section · bar {index + 1}
                <input
                  value={section}
                  maxLength={160}
                  onChange={(e) => caption(e.target.value)}
                  placeholder="Verse, refrain, solo…"
                />
              </label>
              <h3>Chord symbols</h3>
              {chords.length > 0 && (
                <small>Start in quarters from zero. Enter symbols such as Dm7 or G/B.</small>
              )}
              {chords.map((c, i) => (
                <div key={i} className="ens-chord">
                  <label>
                    Start
                    <input
                      type="number"
                      min="0"
                      step="any"
                      required
                      value={isNaN(c.start) ? '' : c.start}
                      onChange={(e) =>
                        setChords(
                          chords.map((x, k) => (k === i ? { ...x, start: e.target.valueAsNumber } : x))
                        )
                      }
                    />
                  </label>
                  <label>
                    Chord
                    <input
                      required
                      value={c.symbol}
                      maxLength={160}
                      placeholder="Cmaj7"
                      onChange={(e) =>
                        setChords(chords.map((x, k) => (k === i ? { ...x, symbol: e.target.value } : x)))
                      }
                    />
                  </label>
                  <button
                    type="button"
                    className="icon"
                    aria-label={'Remove chord ' + (i + 1)}
                    onClick={() => setChords(chords.filter((_, k) => i !== k))}
                  >
                    <X />
                  </button>
                </div>
              ))}
              <button type="button" className="outlined" disabled={chords.length >= 128} onClick={add}>
                <Plus />
                Add chord
              </button>
            </>
          ) : (
            <small>Return to the current bar to edit its section and symbols by hand.</small>
          )}
          <button className="primary" disabled={!Object.keys(changed).length}>
            Apply changes
          </button>
          <button className="outlined" name="infer" type="submit" disabled={allProtected}>
            Infer chords
          </button>
          <small>Inference also applies pending range settings. Undo restores the previous score.</small>
        </fieldset>
      </form>
    </>
  )
}
