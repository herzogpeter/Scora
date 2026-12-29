import { useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { FileUp } from 'lucide-react'
import type { EnsembleContext } from './Ensemble'
import { pitchName } from './EnsembleSheet'
import type { EnsembleScore } from './ensembleTypes'
import { json, send } from './model'
import './scoreGuide.css'

type Difference = {
  kind: string
  bar: number
  draft_bar: number
  expected: string | null
  observed: string | null
  seconds: number
}
type Result = { aligned: EnsembleScore; total: number; differences: Difference[] }

function performanceOrder(value: string) {
  if (!value.trim()) return null
  const order: number[] = []
  for (const part of value.split(',')) {
    const m = /^(\d+)(?:\s*[-–]\s*(\d+))?$/.exec(part.trim())
    const first = Number(m?.[1])
    const last = Number(m?.[2] ?? first)
    if (!m || first < 1 || last < first || !Number.isSafeInteger(last))
      throw Error('Use positive bar numbers or ascending ranges, separated by commas.')
    if (order.length + last - first + 1 > 4000) throw Error('Keep the performance within 4,000 bars.')
    for (let i = first; i <= last; i++) order.push(i)
  }
  return order
}

function timing(value: string) {
  const anchors: Record<number, number> = {}
  if (!value.trim()) return anchors
  for (const part of value.split(',')) {
    const m = /^(\d+)\s*:\s*(\d+(?:\.\d+)?|\.\d+)$/.exec(part.trim())
    const bar = Number(m?.[1])
    const t = Number(m?.[2])
    if (!m || !Number.isSafeInteger(bar) || bar < 1 || !Number.isFinite(t) || Object.hasOwn(anchors, bar))
      throw Error('Give each anchor a unique bar number and a time in seconds, such as 2:4.5.')
    anchors[bar] = t
  }
  const times = Object.keys(anchors)
    .map(Number)
    .sort((a, b) => a - b)
    .map((k) => anchors[k])
  if (times.some((t, i) => i > 0 && times[i - 1] >= t))
    throw Error('Anchor times must increase with the bar numbers.')
  return anchors
}

function describe(score: EnsembleScore, bar: number, id: string | null) {
  const n = score.bars[bar]?.notes.find((n) => n.id === id)
  if (!n) return '—'
  const staff = score.tracks.find((t) => t.id === n.track)
  return [
    staff?.name ?? n.track,
    pitchName(n.pitch),
    'voice ' + n.voice,
    +n.start.toFixed(4) + ' + ' + +n.duration.toFixed(4),
  ].join(' · ')
}

export function ScoreGuide({ ctx }: { ctx: EnsembleContext }) {
  const { score, go, select } = ctx
  const [file, choose] = useState<File>()
  const [work, setWork] = useState<'compare' | 'save'>()
  const [error, fail] = useState('')
  const [saved, setSaved] = useState('')
  const [answer, show] = useState<{ score: EnsembleScore; result: Result }>()
  const [limit, more] = useState(15)
  const request = useRef<AbortController | null>(null)
  const result = answer?.score === score ? answer.result : undefined
  function reset() {
    fail('')
    show(undefined)
    more(15)
  }
  useLayoutEffect(() => {
    reset()
    setWork((work) => (work === 'compare' ? undefined : work))
    return () => request.current?.abort()
  }, [score])

  async function compare(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!file || work) return
    reset()
    setSaved('')
    const controller = new AbortController()
    request.current = controller
    try {
      const form = new FormData(e.currentTarget)
      const order = performanceOrder(String(form.get('order')))
      const anchors = timing(String(form.get('anchors')))
      const transpose = Number(form.get('transpose'))
      if (!Number.isInteger(transpose) || Math.abs(transpose) > 24)
        throw Error('Transpose by a whole number of semitones between −24 and 24.')
      const body = new FormData()
      body.append('file', file)
      body.append('draft', new Blob([JSON.stringify(score)], { type: 'application/json' }), 'draft.json')
      body.append('options', JSON.stringify({ order, anchors, transpose }))
      setWork('compare')
      const result = await json<Result>('ensemble/guide', { method: 'POST', body, signal: controller.signal })
      if (!controller.signal.aborted) show({ score, result })
    } catch (e) {
      if (!controller.signal.aborted) fail((e as Error).message)
    } finally {
      if (!controller.signal.aborted) setWork(undefined)
    }
  }
  async function save() {
    if (!result || work || saved) return
    setWork('save')
    fail('')
    try {
      const copy = await json<EnsembleScore>(
        'ensemble/guide/copy',
        send({ source: score.id, aligned: result.aligned })
      )
      setSaved(copy.title)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      setWork(undefined)
    }
  }
  function focus(d: Difference) {
    const n = score.bars[d.draft_bar]?.notes.find((n) => n.id === d.observed)
    go(d.draft_bar)
    if (n) select(n.track, n.id)
  }
  return (
    <details className="ens-guide">
      <summary>Align a score to this recording</summary>
      <p>
        Choose a local MusicXML, MXL or MIDI score. Check differences by ear. Editions, repeats and
        performance choices can all affect the comparison.
      </p>
      <form onSubmit={compare} onChange={reset}>
        <fieldset disabled={!!work}>
          <label className="ens-reference">
            <FileUp /> {file ? 'Replace score' : 'Choose local score'}
            <input
              type="file"
              aria-label="Guide score"
              accept=".musicxml,.xml,.mxl,.mid,.midi"
              onChange={(e) => {
                const next = e.target.files?.[0]
                if (next) choose(next)
                e.target.value = ''
              }}
            />
          </label>
          {file && <small>{file.name}</small>}
          <label>
            Performance order
            <input name="order" placeholder="1-8, 1-4, 12-20" autoComplete="off" />
          </label>
          <small>List source bars from 1. Repeat or skip ranges as played. Leave blank for file order.</small>
          <label>
            Transpose guide · semitones
            <input name="transpose" type="number" min="-24" max="24" step="1" defaultValue="0" required />
          </label>
          <label>
            Timing anchors
            <input name="anchors" placeholder="1:0.5, 9:18.25" autoComplete="off" />
          </label>
          <small>Optional bar:seconds pairs. Count bars from 1 in performance order.</small>
          <button className="outlined" type="submit" disabled={!file}>
            {work === 'compare' ? 'Aligning…' : 'Align and compare'}
          </button>
        </fieldset>
      </form>
      {work === 'compare' && (
        <button
          className="link"
          onClick={() => {
            request.current?.abort()
            setWork(undefined)
          }}
        >
          Cancel alignment
        </button>
      )}
      {error && <p role="alert">{error}</p>}
      {result && (
        <section>
          <h3>{result.aligned.title}</h3>
          <small>
            {result.aligned.bars.length} bars · {result.aligned.tracks.length} parts · {result.total}{' '}
            {result.total === 1 ? 'difference' : 'differences'}
          </small>
          {!saved && (
            <button className="primary" disabled={!!work} onClick={save}>
              {work === 'save' ? 'Saving copy…' : 'Save aligned copy'}
            </button>
          )}
          <small>The copy uses the supplied notation. Your draft and its unsaved edits stay here.</small>
        </section>
      )}
      {saved && <p role="status">Saved “{saved}”. Open it from the Library when ready.</p>}
      {result && result.differences.length > 0 && (
        <section>
          <small>Choose a row to inspect the draft. Start + duration are in quarter notes.</small>
          {result.differences.slice(0, limit).map((d, i) => (
            <button
              className="ens-guide-diff"
              key={i}
              type="button"
              onClick={() => focus(d)}
              aria-pressed={ctx.index === d.draft_bar && (ctx.note?.id ?? null) === d.observed}
            >
              <strong>
                {d.kind.replaceAll('_', ' ')} · {d.seconds.toFixed(2)} s
              </strong>
              <span>
                Guide bar {d.bar + 1} · {describe(result.aligned, d.bar, d.expected)}
              </span>
              <span>
                Draft bar {d.draft_bar + 1} · {describe(score, d.draft_bar, d.observed)}
              </span>
            </button>
          ))}
          {result.differences.length > limit && (
            <button className="outlined" onClick={() => more(limit + 15)}>
              Show more differences
            </button>
          )}
          {result.total > result.differences.length && (
            <small>
              Showing the first {result.differences.length} of {result.total} differences.
            </small>
          )}
        </section>
      )}
    </details>
  )
}
