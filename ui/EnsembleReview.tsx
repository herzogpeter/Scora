import { AcousticReview } from './AcousticReview'
import { ScoreGuide } from './ScoreGuide'
import { useEffect, useState } from 'react'
import { Check, FileUp, X } from 'lucide-react'
import { json, send } from './model'
import type { EnsembleContext } from './Ensemble'
import type { EnsembleScore, Profile } from './ensembleTypes'
import './ensembleReview.css'

type Finding = {
  id: string
  bar: number
  track: string
  note: string
  severity: 'high' | 'medium' | 'low'
  category: 'style' | 'notation'
  title: string
  reason: string
  fix: string
  source: string
}
type Assessment = {
  accuracy: number | null
  agreement: number | null
  style: number | null
  notation: number | null
  scoring: string
  coverage: { style: number; notation: number }
  scope: string
  findings: Finding[]
  comparison: {
    matched: number
    reference: number
    estimated: number
    precision: number | null
    recall: number | null
    f1: number | null
  } | null
}
const scores = [
  ['accuracy', 'Transcription'],
  ['agreement', 'Recording'],
  ['style', 'Style'],
  ['notation', 'Notation'],
] as const
const percent = (n: number | null) => (n === null ? '—' : (n * 100).toFixed(1) + '%')

export function EnsembleReview({ ctx }: { ctx: EnsembleContext }) {
  const { score, index, update, go, select, reviewing = true } = ctx
  const [profiles, list] = useState<Profile[]>([])
  const [reference, setReference] = useState<EnsembleScore | null>(null)
  const [severity, filter] = useState('')
  const [category, categorize] = useState('')
  const [local, here] = useState(false)
  const [limit, expand] = useState(25)
  const [assessment, show] = useState<{
    score: EnsembleScore
    reference: EnsembleScore | null
    report: Assessment
  }>()
  const [error, fail] = useState('')
  const [fileError, reject] = useState('')
  const [retry, again] = useState(0)
  const report =
    assessment?.score === score && assessment.reference === reference ? assessment.report : undefined
  const profile = profiles.find((p) => p.id === score.profile)
  const accepted = new Set(score.accepted)
  const open = report?.findings.filter((f) => !accepted.has(f.id))
  const visible = open?.filter(
    (f) =>
      (!severity || severity === f.severity) &&
      (!category || f.category === category) &&
      (!local || f.bar === index + 1)
  )
  useEffect(() => {
    if (!reviewing || profiles.length) return
    const ctrl = new AbortController()
    json<Profile[]>('ensemble/profiles', { signal: ctrl.signal })
      .then(list)
      .catch((e) => {
        if (!ctrl.signal.aborted) ctx.warn(e.message)
      })
    return () => ctrl.abort()
  }, [reviewing, profiles.length])
  useEffect(() => {
    if (!reviewing) return
    fail('')
    const ctrl = new AbortController()
    const timer = setTimeout(async () => {
      try {
        const report = await json<Assessment>('ensemble/assess', {
          ...send({ score, reference }),
          signal: ctrl.signal,
        })
        if (!ctrl.signal.aborted) show({ score, reference, report })
      } catch (e) {
        if (!ctrl.signal.aborted) fail((e as Error).message)
      }
    }, 240)
    return () => {
      clearTimeout(timer)
      ctrl.abort()
    }
  }, [score, reference, reviewing, retry])
  async function load(file: File) {
    try {
      if (file.size > 32 * 1024 * 1024) throw Error('Choose a reference smaller than 32 MiB.')
      const ref = JSON.parse(await file.text())
      if (ref?.version !== 2 || !Array.isArray(ref.bars) || !Array.isArray(ref.tracks))
        throw Error('Use an ensemble Score JSON file.')
      setReference(ref)
      reject('')
    } catch (e) {
      reject(e instanceof SyntaxError ? 'Invalid JSON reference.' : (e as Error).message)
      setReference(null)
    }
  }
  const comparison = report?.comparison
  return (
    <div className="ens-review">
      <label>
        Analysis profile
        <select value={score.profile} onChange={(e) => update({ ...score, profile: e.target.value })}>
          {!profile && <option value={score.profile}>{score.profile}</option>}
          {profiles.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      {profile && <p>Changing the analysis leaves the instrument list intact.</p>}
      <div className="ens-meters" aria-label="Independent measures">
        {scores.map(([key, label]) => {
          const n = report?.[key]
          return (
            <div key={key}>
              <small>{key === 'accuracy' && score.assisted ? 'Reference match' : label}</small>
              <strong>
                {n == null ? '—' : +n.toFixed(1)}
                {n != null && <small> / 100</small>}
              </strong>
              <i>
                <b style={{ width: (n ?? 0) + '%' }} />
              </i>
            </div>
          )
        })}
      </div>
      {score.assisted && (
        <p>
          This copy uses supplied notation. Agreement with its source score cannot verify transcription
          accuracy.
        </p>
      )}
      <AcousticReview ctx={ctx} />
      {score.audio && <ScoreGuide ctx={ctx} />}
      <details>
        <summary>How scores work</summary>
        <p>
          Transcription is exact note F1 against an independently checked score. Use matching bar and staff
          order. Comparing a draft to itself cannot verify accuracy.
        </p>
        <p>
          Recording measures audio support where available. Style checks the chosen conventions. Notation
          checks the written score. A dash means insufficient evidence.
        </p>
        {report?.scope && <p>{report.scope}</p>}
        {report?.scoring && <p>{report.scoring}</p>}
        {report?.coverage && (
          <p>
            Applicable staff and bar pairs · Style {report.coverage.style} · Notation{' '}
            {report.coverage.notation}
          </p>
        )}
      </details>
      <label className="ens-reference">
        <FileUp />
        {reference ? 'Replace reference' : 'Compare reference JSON'}
        <input
          aria-label="Reference score JSON"
          type="file"
          accept=".json"
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file) void load(file)
          }}
        />
      </label>
      {fileError && <p role="alert">{fileError}</p>}
      {reference && (
        <div className="ens-stack">
          <small>{typeof reference.title === 'string' ? reference.title : 'Reference'}</small>
          <button className="icon end" aria-label="Remove reference" onClick={() => setReference(null)}>
            <X />
          </button>
        </div>
      )}
      {comparison && (
        <p>
          {comparison.matched} matched · {comparison.estimated} estimated · {comparison.reference} reference
          <br />
          Precision {percent(comparison.precision)} · Recall {percent(comparison.recall)}
        </p>
      )}
      {!reference && !score.assisted && (
        <small>Use a checked score with the same staff order to verify accuracy.</small>
      )}
      {error ? (
        <p role="alert">
          {error}{' '}
          <button className="link" onClick={() => again(retry + 1)}>
            Retry
          </button>
        </p>
      ) : (
        !report && <small role="status">Checking score…</small>
      )}
      <hr />
      <h2>
        Findings{' '}
        <small className="end">
          {visible?.length ?? '—'} / {open?.length ?? '—'}
        </small>
      </h2>
      <div className="ens-row">
        <select aria-label="Finding severity" value={severity} onChange={(e) => filter(e.target.value)}>
          <option value="">All levels</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
        </select>
        <select aria-label="Finding category" value={category} onChange={(e) => categorize(e.target.value)}>
          <option value="">All checks</option>
          <option value="style">Style</option>
          <option value="notation">Notation</option>
        </select>
      </div>
      <label className="ens-check">
        <input type="checkbox" checked={local} onChange={(e) => here(e.target.checked)} />
        Only bar {index + 1}
      </label>
      {score.accepted.length > 0 && (
        <button className="ens-quiet" onClick={() => update({ ...score, accepted: [] })}>
          Restore accepted findings ({score.accepted.length})
        </button>
      )}
      {visible?.length === 0 && <small>No open findings match these filters.</small>}
      {visible?.slice(0, limit).map((f) => (
        <div key={f.id} className={'ens-flag ' + f.severity}>
          <button
            onClick={() => {
              go(f.bar - 1)
              if (f.track) select(f.track, f.note || undefined)
            }}
          >
            <small>
              {f.severity} · Bar {f.bar}{' '}
              {f.track && '· ' + (score.tracks.find((t) => t.id === f.track)?.name ?? f.track)}
            </small>
            {f.title}
          </button>
          <p>{f.reason}</p>
          <p>{f.fix}</p>
          <small>{f.source}</small>
          <button
            className="link"
            onClick={() => update({ ...score, accepted: [...new Set([...score.accepted, f.id])] })}
          >
            <Check />
            Accept as stylistic choice
          </button>
        </div>
      ))}
      {visible && visible.length > limit && (
        <button className="outlined" onClick={() => expand(limit + 25)}>
          Show more findings
        </button>
      )}
    </div>
  )
}
