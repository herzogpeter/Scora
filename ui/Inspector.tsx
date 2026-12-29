import { useEffect, useMemo, useState } from 'react'
import {
  AudioLines,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  EyeOff,
  ExternalLink,
  FileText,
  History,
  Info,
  ListFilter,
  MicVocal,
  OctagonAlert,
  PencilLine,
  Piano,
  SlidersHorizontal,
  TriangleAlert,
  Trophy,
  X,
} from 'lucide-react'
import { timeAt, beat, colors, names, type Report, type Project, type Flag, type Rule } from './model'
import type { Transport } from './transport'
import { Accuracy } from './Accuracy'
import './editorial.css'

function InstrumentIcon({ index }: { index: number }) {
  if (index === 0) return <MicVocal />
  if (index === 3) return <Piano />
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M16.5 6.5 21 2m-2 0 3 3m-8.5 5.5 5.5-5.6M6 18l5-5m4-2c.3.6.3 1.2.1 1.8a4 4 0 0 0 2.7-1.2c2.1-2.2 1-4.9-.9-6.1s-5.1-.1-5.4 2.6c.7 0 1 .4 1.1 1.1C12.5 10 11 10.9 10 10c-1-1.2-2.4-1.5-4-.6-3.5 2-4.8 6.9-1.4 10s6.8 2.1 9.2-.7c1.3-1.5 1.5-3.2.2-4.4-.9-.8-.3-2 .9-2.3M8 13l3 3" />
    </svg>
  )
}

function Severity({ weight, severity }: Pick<Flag, 'severity' | 'weight'>) {
  const level = severity[0].toUpperCase() + severity.slice(1) + ' severity'
  return (
    <span className={'severity w' + weight} title={level} role="img" aria-label={level}>
      {weight === 3 ? <OctagonAlert /> : weight === 2 ? <TriangleAlert /> : <Info />}
    </span>
  )
}
export function Reference({ rule }: { rule: Rule }) {
  return (
    <a className="reference" target="_blank" href={rule.url} rel="noreferrer">
      {rule.author}, <em>{rule.work}</em> · {rule.locator} <ExternalLink size={12} />
    </a>
  )
}

function Finding({
  flag: f,
  rule,
  p,
  open,
  onToggle,
  edit,
  decide,
  busy,
}: {
  flag: Flag
  rule: Rule
  p: Project
  open: boolean
  onToggle: () => void
  edit: () => void
  decide: (next: Project) => void
  busy: boolean
}) {
  return (
    <article className={'finding ' + (open ? 'open' : '')}>
      <button className="finding-title" onClick={onToggle} aria-expanded={open}>
        <Severity weight={f.weight} severity={f.severity} />
        <span className="finding-text">
          <strong>{f.title}</strong>
          <small>
            {rule.author} <i>·</i>{' '}
            {f.voices.map((v) => (names[v] ?? 'Keyboard').replace('Basso continuo', 'Continuo')).join(' & ')}
          </small>
        </span>
        <span className="badge">Bar {f.bar + 1}</span>
        {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
      </button>
      {open && (
        <div className="explanation">
          <p>
            <b>Beat {beat(f.tick, p)}. </b>
            {f.detail}
          </p>
          <p>{f.advice}</p>
          <details>
            <summary>How this was checked</summary>
            <p>{rule.procedure}</p>
          </details>
          <Reference rule={rule} />
          <button className="outlined" onClick={edit}>
            <PencilLine />
            Edit bar {f.bar + 1}
          </button>
          <div className="finding-decisions">
            <button disabled={busy} onClick={() => decide({ ...p, accepted: [...p.accepted, f.id] })}>
              <CheckCircle2 size={15} /> Accept as stylistic choice
            </button>
            <button disabled={busy} onClick={() => decide({ ...p, ignored: [...p.ignored, f.rule] })}>
              <EyeOff size={15} /> Ignore for this project
            </button>
            <small>
              Accept just this finding, or ignore this rule in every bar. Restore either under Saved choices.
            </small>
          </div>
        </div>
      )}
    </article>
  )
}

type DecisionProps = {
  p: Project
  r: Report
  decide: (next: Project) => void
  busy: boolean
}
function SavedChoices({ p, r, decide, busy }: DecisionProps) {
  const [limit, setLimit] = useState(40)
  const byId = useMemo(() => new Map(r.dismissed.map((f) => [f.id, f])), [r])
  return (
    <div className="findings-scroll saved-choices">
      <div className="choice-heading">
        <strong>Saved choices</strong>
        <button className="end" disabled={busy} onClick={() => decide({ ...p, accepted: [], ignored: [] })}>
          Restore all
        </button>
      </div>
      {p.ignored.map((key) => {
        const hidden = r.dismissed.filter((f) => f.rule === key)
        const rule = r.rules[key]
        return (
          <div key={key} className="choice-row">
            <div>
              <strong>{hidden[0]?.title || key.replaceAll('_', ' ')}</strong>
              <small>
                {rule?.author} · Ignored rule · {hidden.length} current
              </small>
            </div>
            <button
              disabled={busy}
              onClick={() => decide({ ...p, ignored: p.ignored.filter((k) => k !== key) })}
            >
              Restore rule
            </button>
          </div>
        )
      })}
      {p.accepted.slice(0, limit).map((id) => {
        const flag = byId.get(id)
        const [rule, bar, tick] = id.split(':')
        return (
          <div key={id} className="choice-row">
            <div>
              <strong>{flag?.title || rule.replaceAll('_', ' ')}</strong>
              <small>
                Bar {bar} · Beat {beat(+tick, p)} · {flag ? 'Accepted' : 'No longer flagged'}
              </small>
              {p.ignored.includes(rule) && <small>Rule also ignored</small>}
            </div>
            <button
              disabled={busy}
              onClick={() => decide({ ...p, accepted: p.accepted.filter((k) => k !== id) })}
            >
              Restore finding
            </button>
          </div>
        )
      })}
      {p.accepted.length > limit && (
        <button className="more" onClick={() => setLimit(limit + 40)}>
          Show more choices
        </button>
      )}
    </div>
  )
}
const meterColors = ['#71d6b8', '#f0bc72', '#ae96ff', '#70c3ee']
export function Inspector({
  p,
  r,
  tr,
  download,
  load,
  showRules,
  edit,
  showReport,
  save,
  region,
}: {
  p: Project
  r: Report
  tr: Transport
  download: (ext: string, cached?: Blob) => Promise<void>
  load: (id: string) => Promise<void>
  showRules: () => void
  edit: (i: number) => void
  showReport: () => void
  save: (next: Project) => Promise<boolean>
  region: (flag: Flag | null) => void
}) {
  const [filter, setFilter] = useState('')
  const [severity, setSeverity] = useState<Flag['severity'] | ''>('')
  const [open, setOpen] = useState('')
  const [choices, setChoices] = useState(false)
  const [busy, setBusy] = useState(false)
  const [mixOpen, setMixOpen] = useState(true)
  const [filterOpen, showFilter] = useState(false)
  const [page, setPage] = useState(40)
  const saved = p.ignored.length + p.accepted.length
  const filtered = useMemo(
    () => r.flags.filter((f) => (!filter || f.category === filter) && (!severity || f.severity === severity)),
    [r, filter, severity]
  )
  useEffect(() => {
    if (!saved) setChoices(false)
    if (open && !filtered.some((f) => f.id === open)) setOpen('')
  }, [saved, open, filtered])
  useEffect(() => {
    if (!open) return
    const selected = filtered.find((f) => f.id === open)
    if (selected) region(selected)
    return () => region(null)
  }, [open, filtered])
  async function decide(next: Project) {
    if (busy) return
    setBusy(true)
    try {
      if (await save(next)) setOpen('')
    } finally {
      setBusy(false)
    }
  }
  function resetList() {
    showFilter(false)
    setOpen('')
    setChoices(false)
    setPage(40)
  }
  function toggleCategory(c: string) {
    setFilter(filter === c ? '' : c)
    resetList()
  }
  return (
    <aside>
      <section className="evaluation">
        <div className="panel-title">
          <Trophy className="colored" />
          <h2>Historical review</h2>
          <button
            className="editorial-action end"
            aria-label="Editorial report"
            title="Editorial report"
            onClick={showReport}
          >
            <FileText size={15} /> Report
          </button>
          <button
            className="icon"
            onClick={showRules}
            title="Evaluation rules and sources"
            aria-label="Evaluation rules and sources"
          >
            <Info />
          </button>
        </div>
        <div className="rating">
          <button className="ring" onClick={showRules} title="How the score is calculated">
            <svg viewBox="0 0 106 106">
              <circle cx="53" cy="53" r="47" stroke="#32343c" />
              <circle
                cx="53"
                cy="53"
                r="47"
                stroke="var(--accent)"
                strokeLinecap="round"
                pathLength={100}
                strokeDasharray={(r.score || 0) + ' 100'}
                transform="rotate(-90 53 53)"
              />
            </svg>
            <span>
              {r.score ?? '–'}
              <small>/ 100</small>
            </span>
          </button>
          <div className="metrics">
            {Object.entries(r.metrics).map(([category, val], i) => (
              <button
                key={category}
                className={filter === category ? 'selected' : ''}
                onClick={() => toggleCategory(category)}
                title={'Filter findings by ' + category}
              >
                <span>
                  {category}
                  <b>{val ?? '—'}</b>
                </span>
                <div>
                  <i style={{ backgroundColor: meterColors[i], width: (val ?? 0) + '%' }} />
                </div>
              </button>
            ))}
          </div>
        </div>
        {r.figure_context && (
          <details className="figure-evidence">
            <summary>Figure readings · Bar {tr.bar + 1}</summary>
            <p>
              {p.bars[tr.bar].ai_figures
                ? 'Model edits'
                : p.bars[tr.bar].source_measure
                  ? 'Edition or edited figures'
                  : p.bars[tr.bar].figures_edited
                    ? 'Edited figures'
                    : 'Local inference'}{' '}
              · Verify against an independent source.
            </p>
            {r.figure_context[tr.bar]?.map((x) => (
              <button type="button" key={x.tick} onClick={() => tr.seek(timeAt(p, tr.bar, x.tick))}>
                <strong>
                  Beat {beat(x.tick, p)} · {x.figure || 'Unfigured'}
                </strong>
                {x.reason}
                {x.alternatives.length ? ' Also consider ' + x.alternatives.join(' or ') + '.' : ''}
              </button>
            ))}
            <button type="button" onClick={() => edit(tr.bar)}>
              Edit figures in bar {tr.bar + 1}
            </button>
          </details>
        )}
        <Accuracy p={p} tr={tr} download={download} load={load} />
      </section>
      <section className="findings">
        <div className="panel-title">
          <h2>Findings</h2>
          <span className="count">{filtered.length}</span>
          {saved > 0 && (
            <button
              className={'editorial-action end ' + (choices ? 'selected' : '')}
              aria-label="Saved choices"
              aria-pressed={choices}
              title="Saved choices"
              onClick={() => {
                setOpen('')
                setChoices(!choices)
                showFilter(false)
              }}
            >
              <History size={15} /> {choices ? 'Back' : 'Saved choices'} · {saved}
            </button>
          )}
          <button
            className={(saved ? '' : 'end ') + 'icon ' + (filterOpen || filter || severity ? 'on' : '')}
            aria-label="Filter findings"
            aria-expanded={filterOpen}
            title="Filter findings"
            onClick={() => showFilter(!filterOpen)}
          >
            <ListFilter />
          </button>
          {filterOpen && (
            <>
              <div className="dismiss" onClick={() => showFilter(false)} />
              <div
                className="menu filter-menu"
                onKeyDown={(e) => {
                  if (e.key === 'Escape') showFilter(false)
                }}
              >
                <small>Severity</small>
                <div className="severity-filter">
                  {(['', 'high', 'medium', 'low'] as const).map((s) => (
                    <button
                      key={s}
                      className={s === severity ? 'chosen' : ''}
                      aria-pressed={s === severity}
                      onClick={() => {
                        setSeverity(s)
                        resetList()
                      }}
                    >
                      {s ? s[0].toUpperCase() + s.slice(1) : 'Any'}
                    </button>
                  ))}
                </div>
                <hr />
                <small>Category</small>
                {['', ...Object.keys(r.metrics)].map((c) => (
                  <button className={c === filter ? 'chosen' : ''} key={c} onClick={() => toggleCategory(c)}>
                    {c || 'All categories'}
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
        {!choices && (filter || severity) && (
          <div className="finding-filters">
            {severity && (
              <button
                aria-label="Clear severity filter"
                className="filter-chip"
                onClick={() => {
                  setSeverity('')
                  resetList()
                }}
              >
                {severity[0].toUpperCase() + severity.slice(1)}
                <X size={14} />
              </button>
            )}
            {filter && (
              <button className="filter-chip" onClick={() => toggleCategory(filter)}>
                {filter}
                <X size={14} />
              </button>
            )}
          </div>
        )}
        {choices && saved ? (
          <SavedChoices p={p} r={r} busy={busy} decide={decide} />
        ) : (
          <div className="findings-scroll" key={filter + severity}>
            {!filtered.length && (
              <p className="empty">
                {filter || severity
                  ? 'No findings match these filters.'
                  : r.score === null
                    ? 'Add two sounding parts to begin evaluation.'
                    : 'No active findings for the current checks.'}
              </p>
            )}
            {filtered.slice(0, page).map((f) => (
              <Finding
                key={f.id}
                flag={f}
                rule={r.rules[f.rule]}
                p={p}
                open={f.id === open}
                busy={busy}
                decide={decide}
                onToggle={() => {
                  setOpen(f.id === open ? '' : f.id)
                  if (f.id !== open) {
                    tr.seek(timeAt(p, f.bar, f.tick))
                    requestAnimationFrame(() =>
                      document.querySelector('.finding.open')?.scrollIntoView({ block: 'nearest' })
                    )
                  }
                }}
                edit={() => edit(f.bar)}
              />
            ))}
            {filtered.length > page && (
              <button className="more" onClick={() => setPage(page + 40)}>
                Show more findings
              </button>
            )}
          </div>
        )}
      </section>
      <section className="mixer">
        <div className="panel-title">
          <SlidersHorizontal className="colored" />
          <h2>Instruments</h2>
          <button
            className="icon end"
            title="Toggle instruments"
            aria-label="Toggle instruments"
            onClick={() => setMixOpen(!mixOpen)}
          >
            {mixOpen ? <ChevronDown /> : <ChevronRight />}
          </button>
        </div>
        {mixOpen && (
          <div className="instruments">
            {names.map((name, i) => (
              <div key={name} className={'channel ' + (tr.audible(i) ? '' : 'muted')}>
                <span className="instrument-icon" style={{ color: colors[i] }}>
                  <InstrumentIcon index={i} />
                </span>
                <span>{name}</span>
                {tr.source === 'score' && tr.playing && tr.audible(i) && (
                  <AudioLines className="pulse" size={14} color={colors[i]} />
                )}
                <button
                  title={'Mute ' + name + ' in score playback'}
                  aria-label={'Mute ' + name}
                  className="mute"
                  aria-pressed={tr.mute.includes(i)}
                  onClick={() => tr.mix(i, false)}
                >
                  M
                </button>
                <button
                  title={'Solo ' + name + ' in score playback'}
                  aria-label={'Solo ' + name}
                  aria-pressed={tr.solo.includes(i)}
                  onClick={() => tr.mix(i, true)}
                >
                  S
                </button>
              </div>
            ))}
          </div>
        )}
      </section>
    </aside>
  )
}
