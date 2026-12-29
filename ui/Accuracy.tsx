import { useEffect, useMemo, useRef, useState, type RefObject } from 'react'
import { ChevronRight, Download, FileUp, Play, RefreshCw, Square, X } from 'lucide-react'
import { beat, colors, displayPitch, json, media, names, send, timeAt, type Project } from './model'
import type { Transport } from './transport'
import { ReferenceEdition } from './ReferenceEdition'
import './accuracy.css'

type Metric = {
  matched: number
  estimated: number
  reference: number
  precision: number | null
  recall: number | null
  f1: number | null
}
type Difference = {
  bar: number
  tick: number
  staff: string
  kind: 'extra' | 'missing'
  pitch: string
  duration: number
}
type Calibration = {
  shared_bars: number
  reference: number
  estimates: number
  scored: number
  missed: number
  extra: number
  bins: {
    low: number
    high: number
    count: number
    mean_confidence: number | null
    pitch_attack: number
    duration: number
    staff: number
    exact: number
  }[]
}
export type Comparison = {
  calibration?: Calibration | null
  exact: Metric
  by_staff: Record<string, Metric>
  onset: Metric
  acoustic: Metric
  figures: { literal: Metric; normalized: Metric }
  coverage: { bars: number; reference_bars: number; shared_bars: number }
  examples: Difference[]
}
type Props = {
  p: Project
  tr: Transport
  download: (ext: string, cached?: Blob) => Promise<void>
  load: (id: string) => Promise<void>
}

const percent = (v: number | null) => (v == null ? '—' : (100 * v).toFixed(1) + '%')

function confidence(p: Project) {
  const parts = names.map(() => ({ notes: 0, scored: 0, low: 0, pinned: 0 }))
  for (const b of p.bars) {
    b.parts.forEach((part, i) => {
      const row = parts[i]
      for (const n of part) {
        if (n.p === 'R') continue
        row.notes++
        if (n.locked) row.pinned++
        else if (n.confidence != null) {
          row.scored++
          if (n.confidence < 0.65) row.low++
        }
      }
    })
  }
  const total = (key: keyof (typeof parts)[number]) => parts.reduce((sum, r) => sum + r[key], 0)
  return { parts, notes: total('notes'), low: total('low'), scored: total('scored') }
}

function CalibrationTable({ data }: { data: Calibration | null }) {
  if (!data) return <p>Calibration requires matching meters and reference notes in shared bars.</p>
  const rate = (count: number, total: number) => (
    <td title={total ? count + ' of ' + total : 'No observations'}>
      {percent(total ? count / total : null)}
    </td>
  )
  return (
    <>
      <p>
        Across {data.shared_bars} shared {data.shared_bars === 1 ? 'bar' : 'bars'}, {data.missed} of{' '}
        {data.reference} reference attacks were missed. The draft has {data.extra} unmatched attacks. Missed
        attacks have no confidence value.
      </p>
      {data.scored ? (
        <>
          <div className="calibration-table">
            <table aria-label="Observed agreement by confidence">
              <thead>
                <tr>
                  <th>Confidence</th>
                  <th>Notes</th>
                  <th>Mean</th>
                  <th>Pitch + attack</th>
                  <th>Duration</th>
                  <th>Staff</th>
                  <th>Exact</th>
                </tr>
              </thead>
              <tbody>
                {data.bins.map((row) => (
                  <tr key={row.low}>
                    <th scope="row">
                      {Math.round(row.low * 100)}–{row.high < 1 ? '<' : ''}
                      {Math.round(row.high * 100)}%
                    </th>
                    <td>{row.count}</td>
                    <td>{percent(row.mean_confidence)}</td>
                    {rate(row.pitch_attack, row.count)}
                    {rate(row.duration, row.pitch_attack)}
                    {rate(row.staff, row.pitch_attack)}
                    {rate(row.exact, row.count)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            {data.scored} of {data.estimates} estimated attacks have an unlocked confidence score. Mean is the
            model’s average confidence. Pitch + attack matches the written pitch and start on any staff.
            Duration and staff are measured only among those matches. Exact requires all four attributes
            across all scored attacks.
          </p>
          <p>
            Ties count as one attack. Unisons pair once, preferring the same staff, then equal duration.
            Results describe this comparison only. Small groups and edits can distort the rates.
          </p>
        </>
      ) : (
        <p>No unlocked attacks have a confidence estimate in the shared bars.</p>
      )}
    </>
  )
}

function Results({
  p,
  data,
  jump,
  edition = false,
}: {
  edition?: boolean
  p: Project
  data: Comparison
  jump: (d: Difference) => void
}) {
  const { coverage: c, exact } = data
  const rows: [string, Metric][] = [
    ['Exact notes', exact],
    ...Object.entries(data.by_staff),
    ['Onsets by staff', data.onset],
    ['Literal figures', data.figures.literal],
    ['Equivalent figures', data.figures.normalized],
  ]
  if (!edition) rows.push(['Performance timing', data.acoustic])
  return (
    <section aria-label={edition ? 'Edition agreement' : 'Reference agreement'}>
      <h3>{edition ? 'Agreement with edition' : 'Agreement with reference'}</h3>
      <p role="status">
        {exact.matched} matches · {exact.estimated} estimated notes · {exact.reference} reference notes.
        {c.bars !== c.reference_bars &&
          ' The scores have different lengths. Only ' + c.shared_bars + ' bars overlap.'}
      </p>
      <table>
        <thead>
          <tr>
            <th>Measure</th>
            <th>Precision</th>
            <th>Recall</th>
            <th>F1</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, m]) => (
            <tr key={label}>
              <th scope="row">{label}</th>
              <td>{percent(m.precision)}</td>
              <td>{percent(m.recall)}</td>
              <td>{percent(m.f1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!edition && data.calibration !== undefined && (
        <details>
          <summary>Confidence calibration</summary>
          <CalibrationTable data={data.calibration} />
        </details>
      )}
      <details>
        <summary>How to read the comparison</summary>
        <p>
          Exact matches require the same staff, pitch, bar, position and written duration. The onset measure
          ignores duration. Precision counts the share of estimates that match. Recall counts the share of
          reference notes recovered. F1 combines them using the harmonic mean.
        </p>
        <p>
          Performance timing assumes the same recording and time origin. It allows 50 ms at the start, 50
          cents in pitch and the greater of 50 ms or 20% of the reference duration at the end. Check figures
          against an independently marked bass. Dashes indicate unavailable measurements.
        </p>
      </details>
      {data.examples.length > 0 && (
        <details>
          <summary>Inspect differences</summary>
          {data.examples.map((d, i) => (
            <button key={i} className="accuracy-diff" disabled={d.bar > c.bars} onClick={() => jump(d)}>
              <span>
                Bar {d.bar} · Beat {beat(d.tick, p)}
              </span>
              <span>{d.staff}</span>
              <span>
                {d.kind === 'extra' ? 'Extra' : 'Missing'} {displayPitch(d.pitch)}
              </span>
              <ChevronRight size={14} />
            </button>
          ))}
        </details>
      )}
    </section>
  )
}

type Finding = {
  bar: number
  tick: number
  staff: string
  reason: string
  alternative: string
  seconds: number
  end: number
}
type Evidence = { available: boolean; findings: Finding[] }
type CachedScan = { project: Project; data: Evidence }

function RecordingEvidence({
  p,
  cache,
  volume,
  jump,
}: {
  p: Project
  cache: RefObject<CachedScan | null>
  volume: number
  jump: (d: Finding) => void
}) {
  const [data, setData] = useState<Evidence>()
  const [error, warn] = useState('')
  const [run, refresh] = useState(0)
  const [staff, filter] = useState('')
  const [limit, show] = useState(12)
  const player = useRef<HTMLAudioElement>(null)
  const frame = useRef(0)
  const [active, select] = useState<Finding>()
  useEffect(() => {
    if (cache.current?.project === p) {
      setData(cache.current.data)
      return
    }
    const scan = new AbortController()
    setData(undefined)
    warn('')
    json<Evidence>('listen', { ...send(p), signal: scan.signal })
      .then((result) => {
        if (scan.signal.aborted) return
        cache.current = { project: p, data: result }
        setData(result)
      })
      .catch((e) => {
        if (!scan.signal.aborted) warn(e.message)
      })
    return () => scan.abort()
  }, [p, cache, run])
  useEffect(() => {
    const audio = player.current
    return () => {
      cancelAnimationFrame(frame.current)
      audio?.pause()
    }
  }, [])
  function stop() {
    cancelAnimationFrame(frame.current)
    player.current?.pause()
    select(undefined)
  }
  async function listen(d: Finding) {
    const audio = player.current
    stop()
    if (!audio || active === d) return
    warn('')
    select(d)
    try {
      audio.volume = volume
      audio.currentTime = d.seconds
      await audio.play()
      const check = () => {
        if (audio.ended || audio.currentTime >= d.end) stop()
        else frame.current = requestAnimationFrame(check)
      }
      check()
    } catch (e) {
      if ((e as Error).name === 'AbortError') return
      stop()
      warn('Could not play this excerpt. Check the local recording.')
    }
  }
  function reset() {
    stop()
    filter('')
    show(12)
    cache.current = null
    refresh((n) => n + 1)
  }
  const all = data?.findings ?? []
  const options = [...new Set(all.map((d) => d.staff))]
  const rows = staff ? all.filter((d) => d.staff === staff) : all
  const pending = !data && !error
  return (
    <section aria-label="Recording evidence">
      <div className="evidence-title">
        <h3>Listening queue</h3>
        <button className="editorial-action" disabled={pending} onClick={reset}>
          <RefreshCw size={13} /> Rescan
        </button>
      </div>
      <p>
        Listen to the original mix around each estimate. These are leads for review. They do not change the
        score or establish accuracy.
      </p>
      <audio
        ref={player}
        preload="none"
        src={media(p, 'audio.wav')}
        aria-label="Recording excerpt"
        onTimeUpdate={(e) => {
          if (active && !e.currentTarget.seeking && e.currentTarget.currentTime >= active.end) stop()
        }}
      />
      {error && (
        <p className="accuracy-error" role="alert">
          {error}
        </p>
      )}
      {pending && <p role="status">Checking the local recording…</p>}
      {data &&
        (!data.available ? (
          <p role="status">
            Recording evidence is unavailable for this project. Open a local transcription with saved audio
            evidence.
          </p>
        ) : !all.length ? (
          <p role="status">No regions flagged by this check.</p>
        ) : (
          <>
            <div className="evidence-title">
              <p role="status">
                {rows.length} {rows.length === 1 ? 'region' : 'regions'} to review
              </p>
              {options.length > 1 && (
                <select
                  aria-label="Filter recording evidence"
                  value={staff}
                  onChange={(e) => {
                    stop()
                    filter(e.target.value)
                    show(12)
                  }}
                >
                  <option value="">All staves</option>
                  {options.map((name) => (
                    <option key={name}>{name}</option>
                  ))}
                </select>
              )}
            </div>
            <ol className="evidence-list">
              {rows.slice(0, limit).map((d, i) => (
                <li key={i} className={active === d ? 'listening' : ''}>
                  <div>
                    <strong>
                      Bar {d.bar} · Beat {Number(beat(d.tick, p).toFixed(2))} · {d.staff}
                    </strong>
                    <p>{d.reason}</p>
                    {d.alternative && <small>Check {displayPitch(d.alternative)}</small>}
                  </div>
                  <button
                    className="outlined"
                    aria-pressed={active === d}
                    onClick={() => listen(d)}
                    title={d.seconds.toFixed(2) + '–' + d.end.toFixed(2) + ' s'}
                  >
                    {active === d ? (
                      <>
                        <Square size={13} /> Stop
                      </>
                    ) : (
                      <>
                        <Play size={13} /> Listen
                      </>
                    )}
                  </button>
                  <button
                    className="editorial-action"
                    onClick={() => {
                      stop()
                      jump(d)
                    }}
                  >
                    Go to bar <ChevronRight size={14} />
                  </button>
                </li>
              ))}
            </ol>
            {rows.length > limit && (
              <button className="editorial-action" onClick={() => show((n) => n + 12)}>
                Show more regions
              </button>
            )}
          </>
        ))}
    </section>
  )
}

export function Accuracy({ p, tr, download, load }: Props) {
  const [tab, setTab] = useState<'reference' | 'edition' | 'evidence'>('reference')
  const cache = useRef<CachedScan | null>(null)
  const counts = useMemo(() => confidence(p), [p])
  const dialog = useRef<HTMLDialogElement>(null)
  const picker = useRef<HTMLInputElement>(null)
  const [open, setOpen] = useState(false)
  const [file, setFile] = useState<File>()
  const [confirmed, confirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, warn] = useState('')
  const [check, setCheck] = useState<{ score: Project; data: Comparison }>()
  const current = check?.score === p ? check.data : undefined
  useEffect(() => {
    if (open) dialog.current?.showModal()
  }, [open])
  function choose(next?: File) {
    setFile(next)
    confirm(false)
    setCheck(undefined)
    warn('')
  }
  async function compare() {
    if (!file || !confirmed || busy) return
    warn('')
    setBusy(true)
    try {
      const reference = JSON.parse(await file.text())
      const data = await json<Comparison>('accuracy', send({ project: p, reference }))
      setCheck({ score: p, data })
    } catch (err) {
      warn(err instanceof SyntaxError ? 'Choose a valid Scora project JSON file.' : (err as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <button
        className="accuracy-summary"
        aria-label="Transcription accuracy and confidence"
        aria-haspopup="dialog"
        onClick={() => {
          tr.stop()
          setOpen(true)
        }}
      >
        <span>
          Accuracy
          <strong>{current ? percent(current.exact.f1) + ' F1' : check ? 'Recheck' : 'Unverified'}</strong>
        </span>
        <span>
          Confidence<strong>{counts.scored ? counts.low.toLocaleString() + ' low' : 'No estimates'}</strong>
        </span>
        <ChevronRight size={16} />
      </button>
      {open && (
        <dialog
          ref={dialog}
          className="accuracy-dialog"
          aria-labelledby="accuracy-heading"
          onClose={() => setOpen(false)}
          onKeyDown={(e) => e.stopPropagation()}
          onClick={(e) => {
            if (e.target === e.currentTarget) dialog.current?.close()
          }}
        >
          <div className="modal wide">
            <div className="modal-title">
              <h2 id="accuracy-heading">Transcription accuracy and confidence</h2>
              <button className="icon end" aria-label="Close" onClick={() => dialog.current?.close()}>
                <X />
              </button>
            </div>
            <div className="modal-body accuracy-body">
              <div className="accuracy-tabs" role="group" aria-label="Comparison method">
                <button aria-pressed={tab === 'reference'} onClick={() => setTab('reference')}>
                  Verified project
                </button>
                <button aria-pressed={tab === 'edition'} onClick={() => setTab('edition')}>
                  MusicXML edition
                </button>
                <button aria-pressed={tab === 'evidence'} onClick={() => setTab('evidence')}>
                  Recording evidence
                </button>
              </div>
              {tab === 'evidence' ? (
                <RecordingEvidence
                  p={p}
                  cache={cache}
                  volume={tr.volume}
                  jump={(d) => {
                    dialog.current?.close()
                    tr.change('audio')
                    tr.seek(Math.max(p.starts[d.bar - 1], d.seconds))
                  }}
                />
              ) : tab === 'edition' ? (
                <ReferenceEdition p={p} time={tr.time} load={load}>
                  {(data) => (
                    <Results
                      p={p}
                      data={data}
                      edition
                      jump={(d) => {
                        dialog.current?.close()
                        tr.seek(timeAt(p, d.bar - 1, d.tick))
                      }}
                    />
                  )}
                </ReferenceEdition>
              ) : (
                <>
                  <section>
                    <h3>Independent reference</h3>
                    <p>
                      Use a checked transcription of this performance in the same bar order. Scora compares
                      files locally. The historical review score stays separate.
                    </p>
                    <div className="accuracy-controls">
                      <input
                        type="file"
                        accept=".json,application/json"
                        ref={picker}
                        aria-label="Reference project JSON"
                        hidden
                        onChange={(e) => {
                          const next = e.currentTarget.files?.[0]
                          if (next) choose(next)
                          e.currentTarget.value = ''
                        }}
                      />
                      <button disabled={busy} className="outlined" onClick={() => picker.current?.click()}>
                        <FileUp />
                        {file ? 'Replace reference' : 'Choose project JSON'}
                      </button>
                      {file && (
                        <>
                          <span title={file.name}>{file.name}</span>
                          <button
                            className="icon"
                            disabled={busy}
                            aria-label="Remove reference"
                            onClick={() => choose()}
                          >
                            <X />
                          </button>
                        </>
                      )}
                    </div>
                    {file && (
                      <div className="accuracy-controls">
                        <label className="check">
                          <input
                            type="checkbox"
                            checked={confirmed}
                            disabled={busy}
                            onChange={(e) => {
                              confirm(e.target.checked)
                              setCheck(undefined)
                            }}
                          />
                          I’ve independently verified this reference.
                        </label>
                        <button disabled={!confirmed || busy} className="primary end" onClick={compare}>
                          {busy ? 'Comparing…' : 'Compare'}
                        </button>
                      </div>
                    )}
                    {error && (
                      <p className="accuracy-error" role="alert">
                        {error}
                      </p>
                    )}
                    {!current && check && (
                      <p role="status">The score changed. Compare again to update the results.</p>
                    )}
                  </section>
                  {current && (
                    <Results
                      p={p}
                      data={current}
                      jump={(d) => {
                        dialog.current?.close()
                        tr.seek(timeAt(p, d.bar - 1, d.tick))
                      }}
                    />
                  )}
                </>
              )}
              <section>
                <h3>Assignment confidence</h3>
                <p>
                  {counts.scored} of {counts.notes} pitched notes have an active estimate. {counts.low} are
                  below 65%. These estimates help prioritize listening. Pinned notes are excluded from the
                  estimates.
                </p>
                <table>
                  <thead>
                    <tr>
                      <th>Staff</th>
                      <th>Notes</th>
                      <th>Estimated</th>
                      <th>Low</th>
                      <th>Pinned</th>
                    </tr>
                  </thead>
                  <tbody>
                    {counts.parts.map((row, i) => (
                      <tr key={i}>
                        <th scope="row" style={{ color: colors[i] }}>
                          {names[i]}
                        </th>
                        <td>{row.notes}</td>
                        <td>{row.scored}</td>
                        <td>{row.low}</td>
                        <td>{row.pinned}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            </div>
            <div className="actions">
              <button
                style={{ marginRight: 'auto' }}
                onClick={() => download('json', new Blob([JSON.stringify(p)], { type: 'application/json' }))}
              >
                <Download size={15} />
                Download project JSON
              </button>
              <button className="primary" onClick={() => dialog.current?.close()}>
                Done
              </button>
            </div>
          </div>
        </dialog>
      )}
    </>
  )
}
