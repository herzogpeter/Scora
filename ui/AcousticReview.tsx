import { useEffect, useState } from 'react'
import { json, send } from './model'
import type { EnsembleContext } from './Ensemble'
import type { EnsembleScore } from './ensembleTypes'
import { pitchName } from './EnsembleSheet'
import './acousticReview.css'

type Row = { bar: number; id: string; pitch: number; onset: number; release: number; staff: number | null }
const fields = ['pitch', 'onset', 'release', 'staff'] as const
type Field = (typeof fields)[number]
const strength = (r: Row) => Math.min(...fields.map((k) => r[k] ?? 1))

export function AcousticReview({ ctx }: { ctx: EnsembleContext }) {
  const { score, index, go, select, note } = ctx
  const [span, setSpan] = useState(1)
  const [field, order] = useState<Field | 'any'>('any')
  const [state, show] = useState<{
    score: EnsembleScore
    rows?: Row[]
    first: number
    count: number
    error?: string
  }>()
  const [limit, setLimit] = useState(15)
  useEffect(() => {
    show(undefined)
  }, [score])
  const count = Math.min(score.bars.length - index, span)
  async function check() {
    const base = { score, first: index, count }
    setLimit(15)
    show(base)
    try {
      const rows = await json<Row[]>('ensemble/evidence', send({ score, index, count }))
      show((s) => (s === base ? { ...base, rows } : s))
    } catch (e) {
      show((s) => (s === base ? { ...base, error: (e as Error).message } : s))
    }
  }
  const active = state?.score === score ? state : undefined
  const entries = active?.rows
    ?.filter((r) => field === 'any' || r[field] !== null)
    .sort((a, b) => (field === 'any' ? strength(a) - strength(b) : a[field]! - b[field]!))
  const names = new Map(score.tracks.map((t) => [t.id, t.name]))
  if (!score.audio) return null
  return (
    <details className="ens-acoustic">
      <summary>Check notes against audio</summary>
      <p>
        Local evidence for pitch, attack, release and instrument color. Low values can reflect masking or a
        wrong note. These are listening cues, not probabilities.
      </p>
      <div>
        <select aria-label="Bars to check locally" value={count} onChange={(e) => setSpan(+e.target.value)}>
          {Array.from({ length: Math.min(8, score.bars.length - index) }, (_, i) => (
            <option key={i} value={i + 1}>
              {i ? `Bars ${index + 1}–${index + 1 + i}` : `Bar ${index + 1}`}
            </option>
          ))}
        </select>
        <button type="button" disabled={!!active && !active.error && !active.rows} onClick={check}>
          Check locally
        </button>
      </div>
      {active?.error && <span role="alert">{active.error}</span>}
      {active && entries && (
        <>
          <label>
            Weakest first
            <select
              aria-label="Order acoustic evidence"
              value={field}
              onChange={(e) => order(e.target.value as Field | 'any')}
            >
              <option value="any">Any cue</option>
              {fields.map((k, i) => (
                <option key={k} value={k}>
                  {['Pitch', 'Attack', 'Release', 'Instrument'][i]}
                </option>
              ))}
            </select>
          </label>
          <small>
            Bars {active.first + 1}–{active.first + active.count} · {entries.length} notes with evidence
          </small>
          {entries.slice(0, limit).map((row) => {
            const n = score.bars[row.bar].notes.find((n) => n.id === row.id)
            return (
              n && (
                <button
                  className="ens-audit-row"
                  aria-pressed={note?.id === n.id}
                  key={row.id}
                  type="button"
                  onClick={() => {
                    go(row.bar)
                    select(n.track, n.id)
                  }}
                >
                  <strong>
                    {row.bar + 1} · {names.get(n.track)} · {pitchName(n.pitch)} · q {+n.start.toFixed(3)}
                  </strong>
                  {fields.map((k, i) => (
                    <span key={k}>
                      {['Pitch', 'Attack', 'Release', 'Color'][i]}
                      <b data-weak={row[k] === strength(row)}>
                        {row[k] === null ? '—' : Math.round(100 * row[k]!) + '%'}
                      </b>
                    </span>
                  ))}
                </button>
              )
            )
          })}
          {entries.length > limit && (
            <button type="button" onClick={() => setLimit(limit + 25)}>
              More notes
            </button>
          )}
        </>
      )}
    </details>
  )
}
