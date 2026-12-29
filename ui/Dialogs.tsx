import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  BookOpen,
  Check,
  CloudUpload,
  FileAudio,
  LoaderCircle,
  Plus,
  Trash2,
  WandSparkles,
  X,
} from 'lucide-react'
import {
  beat,
  colors,
  json,
  keys,
  names,
  send,
  ticks,
  videoId,
  type Bar,
  type Note,
  type Project,
  type Report,
} from './model'
import { Reference } from './Inspector'
import { Expression } from './Expression'
import { Lyrics } from './Lyrics'
import { Continuo } from './Continuo'
import { Assignment } from './Assignment'
import { UltraReview } from './UltraReview'

type Common = { p: Project; save: (p: Project) => Promise<boolean>; close: () => void }
export function Modal({
  title,
  close,
  children,
  wide = false,
}: {
  title: string
  close?: () => void
  children: ReactNode
  wide?: boolean
}) {
  return (
    <div
      className="modal-back"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close?.()
      }}
    >
      <div className={'modal ' + (wide ? 'wide' : '')} role="dialog" aria-modal aria-label={title}>
        <div className="modal-title">
          <h2>{title}</h2>
          {close && (
            <button className="icon end" onClick={close} aria-label="Close">
              <X />
            </button>
          )}
        </div>
        {children}
      </div>
    </div>
  )
}
export function Rules({ r, close }: { r: Report; close: () => void }) {
  return (
    <Modal title="Evaluation rules" close={close} wide>
      <div className="modal-body rules">
        <p>
          These are review prompts for an aria. Strict species counterpoint, continuo conventions and
          expressive opera writing can disagree. Checks cover the written parts and, when selected, the
          keyboard realization. Style limits are editorial settings.
        </p>
        <h3>How scoring works</h3>
        <p>
          Each tested category starts at 100. Subtract the rounded sum of its weights × 96 ÷ the bar count
          (minimum 8 bars). Scores stop at zero. Accepted findings and ignored rules are excluded. Severity
          filters affect only the displayed list. The ring shows the rounded mean of available categories. A
          dash means insufficient evidence. Scores do not measure transcription accuracy.
        </p>
        {Object.entries(r.rules).map(([id, rule]) => (
          <article key={id}>
            <h3>
              <BookOpen size={16} /> {rule.author} · {rule.category} <small>Weight {rule.weight}</small>
            </h3>
            <p>{rule.procedure}</p>
            <Reference rule={rule} />
          </article>
        ))}
      </div>
    </Modal>
  )
}
function KeySelect({ initial }: { initial: string }) {
  return (
    <label>
      Key
      <select name="key" defaultValue={initial}>
        {keys.map((k) => (
          <option key={k}>{k}</option>
        ))}
      </select>
    </label>
  )
}
function Tuning({ initial }: { initial: number }) {
  return (
    <label>
      Tuning · A4 (Hz)
      <input name="tuning" type="number" min="390" max="466" step=".5" required defaultValue={initial} />
    </label>
  )
}
export function Settings({ p, save, close }: Common) {
  const [pending, setPending] = useState(false)
  return (
    <Modal title="Project settings" close={close}>
      <form
        onSubmit={async (e) => {
          e.preventDefault()
          const data = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
          const bpm = +data.bpm
          setPending(true)
          if (
            await save({
              ...p,
              title: data.title.trim(),
              key: data.key,
              bpm,
              tuning: +data.tuning,
              starts: p.starts.map((t) => (t * p.bpm) / bpm),
            })
          )
            close()
          setPending(false)
        }}
      >
        <div className="modal-body fields">
          <label>
            Project name
            <input defaultValue={p.title} maxLength={120} required name="title" />
          </label>
          <div className="row">
            <KeySelect initial={p.key} />
            <label>
              Tempo · BPM
              <input name="bpm" type="number" min={25} max={240} step=".1" defaultValue={p.bpm} required />
            </label>
            <Tuning initial={p.tuning} />
          </div>
          <p>
            Changing tempo scales the bar grid. Tuning controls the synthesizer. Changing key preserves
            written pitches and figures, then checks them in the new key.
          </p>
          <h3>Source</h3>
          <p>
            {p.id === 'study'
              ? 'Original diagnostic study with synthesized reference audio and intentional transcription errors.'
              : p.model + ' · Local recording'}
          </p>
          <h3>Keyboard shortcuts</h3>
          <div className="shortcuts">
            {Object.entries({
              Space: 'Play / pause',
              '← →': 'Previous / next bar',
              L: 'Loop selected bar',
              E: 'Edit bar',
              '⌘ Z': 'Undo',
              '⇧ ⌘ Z': 'Redo',
            }).map(([k, v]) => (
              <div key={k}>
                <kbd>{k}</kbd>
                {v}
              </div>
            ))}
          </div>
        </div>
        <div className="actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <button className="primary" disabled={pending}>
            Save changes
          </button>
        </div>
      </form>
    </Modal>
  )
}

function Nudges({ side, change }: { side: string; change: (d: number) => void }) {
  return (
    <span className="nudges">
      {[-50, -10, 10, 50].map((ms) => (
        <button
          key={ms}
          className="outlined"
          aria-label={'Nudge ' + side + ' ' + ms + ' ms'}
          type="button"
          onClick={() => change(ms / 1000)}
        >
          {ms > 0 ? '+' : ''}
          {ms} ms
        </button>
      ))}
    </span>
  )
}
const durations: Record<number, string> = {
  16: 'Whole',
  12: 'Dotted half',
  8: 'Half',
  6: 'Dotted 4th',
  4: 'Quarter',
  3: 'Dotted 8th',
  2: 'Eighth',
  1: '16th',
}
const total = (notes: Note[]) => notes.reduce((s, n) => s + n.d, 0)
const figureRows = (marks: Bar['figures']) => Object.entries(marks).map(([t, f]) => ({ t: +t, f }))
export function Edit({
  p,
  r,
  index,
  save,
  close,
  reviewOpen,
}: Common & { r: Report; index: number; reviewOpen: boolean }) {
  const [style, setStyle] = useState(p.ornament_style)
  const [custom, configure] = useState<[number, number]>([p.ornament_rate, p.ornament_lean])
  const [texture, setTexture] = useState(p.continuo_style)
  const [printKeys, setPrintKeys] = useState(p.print_keyboard)
  const [others, setOthers] = useState<Record<number, Bar>>({})
  const [stagedVersion, setStagedVersion] = useState(0)
  const [staging, setStaging] = useState(false)
  const typed = useRef(new WeakSet<Note>())
  const original = p.bars[index]
  const [bar, set] = useState<Bar>(structuredClone(original))
  const [start, from] = useState(p.starts[index]),
    [end, to] = useState(p.starts[index + 1])
  const [figures, setFigures] = useState(() => figureRows(bar.figures))
  const [revision, setRevision] = useState(0)
  const [error, warn] = useState(''),
    [pending, setPending] = useState(false)
  const slots = ticks(p)
  const fits = bar.parts.every((part) => total(part) === slots)
  const build = (b: Bar) => ({ ...p, bars: p.bars.map((v, i) => (i === index ? b : (others[i] ?? v))) })
  function invalidateReview() {
    setRevision((n) => n + 1)
    warn('')
  }
  function fig(rows: typeof figures) {
    setFigures(rows)
    set((b) => (b.ai_figures ? { ...b, ai_figures: false } : b))
    invalidateReview()
  }
  function stage(next: Bar, i: number) {
    setStagedVersion((n) => n + 1)
    if (i !== index) {
      setOthers((prev) => {
        const copy = { ...prev, [i]: next }
        if (next === p.bars[i]) delete copy[i]
        return copy
      })
      return
    }
    set(next)
    setFigures(figureRows(next.figures))
  }
  function change(v: number, fn: (part: Note[]) => void) {
    const b = structuredClone(bar)
    fn(b.parts[v])
    b.parts[v].forEach((note, i) => {
      if (i === 0) note.shift = 0
      if (note.p === 'R') {
        note.lyric = ''
        note.grace = null
        note.ornament = null
      }
      const old = bar.parts[v][i]
      if (!old || note.p !== old.p || note.d !== old.d) {
        note.ai_edited = false
        note.locked = true
        note.confidence = null
      }
    })
    if (b.parts[v].length !== bar.parts[v].length) b.slurs = b.slurs.filter((s) => s[0] !== v)
    else
      b.parts.forEach((line, staff) =>
        line.forEach((n, k) => {
          const old = bar.parts[staff][k]
          // Only a fresh pitch typed into a previously unpinned cell is
          // reviewable until save. Explicit assignment pins never enter this set.
          if (n.d === old.d && (typed.current.has(old) || (!old.locked && n.p !== old.p)))
            typed.current.add(n)
        })
      )
    set(b)
    invalidateReview()
  }
  async function suggest() {
    try {
      const result = await json<Bar['figures'][]>('figures', send(build(bar)))
      fig(figureRows(result[index]))
    } catch {
      warn('Check the pitches and durations before suggesting figures.')
    }
  }
  function invalid(message: string) {
    warn(message)
    return undefined
  }
  function draft(): Project | undefined {
    warn('')
    if (!fits) return invalid('Fill each staff to exactly ' + slots + ' sixteenths.')
    if (bar.parts.some((part) => part.some((n) => !/^([A-G][b#]?[1-7]|R)$/.test(n.p))))
      return invalid('Use written pitches such as Bb4, C#5 or R for a rest.')
    const marks: Record<number, string> = {}
    for (const { t, f } of figures) {
      if (!f) continue
      if (marks[t]) return invalid('Use a single stack per beat, such as 6/4.')
      if (!/^(?:[bn#]?[2-9]|[bn#])(?:\/[bn#]?[2-9]){0,6}$/.test(f))
        return invalid('Check the figures. Examples include 6, 6/4 and 7/#3.')
      marks[t] = f
    }
    const project = build({
      ...bar,
      figures: marks,
      figures_edited: bar.figures_edited || JSON.stringify(marks) !== JSON.stringify(original.figures),
    })
    const starts = [...project.starts]
    starts[index] = start
    starts[index + 1] = end
    if (starts.some((s, i) => !Number.isFinite(s) || s < 0 || (i > 0 && s - starts[i - 1] < 0.1)))
      return invalid('Bar boundaries must increase by at least 0.1 seconds.')
    return {
      ...project,
      starts,
      ornament_style: style,
      ornament_rate: custom[0],
      ornament_lean: custom[1],
      continuo_style: texture,
      print_keyboard: printKeys,
    }
  }
  async function commit() {
    const project = draft()
    if (!project) return
    setPending(true)
    if (await save(project)) close()
    setPending(false)
  }
  const flags = r.flags.filter((f) => f.bar === index)
  return (
    <Modal title={'Edit bar ' + (index + 1)} close={close} wide>
      <div className="modal-body edit">
        <p>
          Enter written pitches (D5, Bb4, C#5) or R for a rest. Each staff must fill {slots} sixteenths in{' '}
          {p.meter}.
        </p>
        {flags.length > 0 && (
          <div className="notice">
            {flags.map((f) => f.title + ' · beat ' + beat(f.tick, p)).join('   /   ')}
          </div>
        )}
        <UltraReview
          open={reviewOpen}
          revision={revision}
          index={index}
          report={r}
          draft={draft}
          stage={stage}
          setStaging={setStaging}
          typed={typed.current}
          lengths={p.bars
            .slice(index, index + 8)
            .map((_, j) => Math.min(j ? p.starts[index + j + 1] : end, p.duration) - start)}
        />
        {Object.keys(others).length > 0 && (
          <div className="notice">
            Also staged in bars{' '}
            {Object.keys(others)
              .map((i) => +i + 1)
              .join(', ')}
            . Apply saves these edits together.{' '}
            <button
              className="link"
              onClick={() => {
                setOthers({})
                invalidateReview()
              }}
            >
              Discard other bars
            </button>
          </div>
        )}
        <Assignment
          bar={bar}
          change={(next) => {
            set(next)
            invalidateReview()
          }}
        />
        <Expression
          p={p}
          bar={bar}
          index={index}
          clues={r.ornaments[index]}
          style={style}
          custom={custom}
          configure={(value) => {
            configure(value)
            invalidateReview()
          }}
          setStyle={(style) => {
            setStyle(style)
            invalidateReview()
          }}
          change={(bar) => {
            set(bar)
            invalidateReview()
          }}
        />
        <Continuo
          p={{ ...p, continuo_style: texture, print_keyboard: printKeys }}
          index={index}
          revision={revision + stagedVersion}
          draft={draft}
          change={(b, st, print) => {
            set(b)
            setTexture(st)
            setPrintKeys(print)
            invalidateReview()
          }}
        />
        <Lyrics
          bar={bar}
          change={(b) => {
            set(b)
            invalidateReview()
          }}
        />
        <section className="edit-part">
          <h3>
            Figured bass {bar.ai_figures && <small className="ai-origin">AI-assisted</small>}
            <button className="link end" disabled={!fits} onClick={suggest}>
              <WandSparkles size={14} />
              Infer from parts
            </button>
          </h3>
          <p>
            Stack intervals with / and use #, b or n before a number. A lone accidental modifies the third.
          </p>
          <div className="notes">
            {figures.map(({ t, f }, i) => (
              <div className="figure" key={i}>
                <select
                  aria-label="Figure beat"
                  value={t}
                  onChange={(e) => fig(figures.map((s, k) => (i === k ? { ...s, t: +e.target.value } : s)))}
                >
                  {Array.from({ length: slots }, (_, k) => (
                    <option key={k} value={k}>
                      Beat {beat(k, p)}
                    </option>
                  ))}
                </select>
                <input
                  aria-label={'Figure at beat ' + beat(t, p)}
                  value={f}
                  placeholder="6/4"
                  onChange={(e) => fig(figures.map((s, k) => (i === k ? { ...s, f: e.target.value } : s)))}
                />
                <button
                  className="icon"
                  title="Remove figure"
                  onClick={() => fig(figures.filter((_, k) => k !== i))}
                >
                  <Trash2 size={15} />
                </button>
              </div>
            ))}
            <button
              className="add"
              title="Add figure"
              onClick={() =>
                fig([
                  ...figures,
                  {
                    t:
                      Array.from({ length: slots }, (_, i) => i).find(
                        (i) => !figures.some((v) => v.t === i)
                      ) ?? 0,
                    f: '',
                  },
                ])
              }
            >
              <Plus size={17} />
            </button>
          </div>
        </section>
        {bar.parts.map((part, v) => (
          <section className="edit-part" key={v}>
            <h3>
              <i style={{ background: colors[v] }} />
              {names[v]}
              <small className={total(part) !== slots ? 'error' : ''}>
                {total(part)} / {slots}
              </small>
            </h3>
            <div className="notes">
              {part.map((n, i) => (
                <div key={i} className="note">
                  <div>
                    <input
                      value={n.p}
                      aria-label={names[v] + ' note ' + (i + 1)}
                      maxLength={3}
                      onChange={(e) =>
                        change(
                          v,
                          (a) =>
                            (a[i].p = e.target.value
                              .replace(/^./, (x) => x.toUpperCase())
                              .replace('♭', 'b')
                              .replace('♯', '#'))
                        )
                      }
                    />
                    <button
                      className="icon"
                      title="Remove note"
                      onClick={() => change(v, (a) => a.splice(i, 1))}
                    >
                      <X size={13} />
                    </button>
                  </div>
                  <select
                    aria-label={names[v] + ' duration ' + (i + 1)}
                    value={n.d}
                    onChange={(e) => change(v, (a) => (a[i].d = +e.target.value))}
                  >
                    {Object.entries(durations)
                      .reverse()
                      .map(([k, name]) => (
                        <option key={k} value={k}>
                          {name}
                        </option>
                      ))}
                  </select>
                  {n.ai_edited && <small className="ai-origin">AI-assisted</small>}
                </div>
              ))}
              <button
                className="add"
                title={'Add note to ' + names[v]}
                onClick={() =>
                  change(v, (a) =>
                    a.push({ p: 'R', d: [16, 12, 8, 6, 4, 3, 2, 1].find((d) => d <= slots - total(a)) || 2 })
                  )
                }
              >
                <Plus size={17} />
              </button>
            </div>
          </section>
        ))}
        <h3 className="nudge-title">Nudge bar boundaries</h3>
        <p>The neighboring bar shares this boundary. Beat timing scales inside both bars.</p>
        <div className="row">
          <label>
            Start (seconds)
            <input
              type="number"
              value={start}
              step=".01"
              onChange={(e) => {
                from(+e.target.value)
                invalidateReview()
              }}
            />
            <Nudges
              side="start"
              change={(d) => {
                from((v) => Math.round((v + d) * 1000) / 1000)
                invalidateReview()
              }}
            />
          </label>
          <label>
            End (seconds)
            <input
              type="number"
              value={end}
              step=".01"
              onChange={(e) => {
                to(+e.target.value)
                invalidateReview()
              }}
            />
            <Nudges
              side="end"
              change={(d) => {
                to((v) => Math.round((v + d) * 1000) / 1000)
                invalidateReview()
              }}
            />
          </label>
        </div>
      </div>
      <div className="actions">
        {error && <span className="error">{error}</span>}
        <button onClick={close}>Cancel</button>
        <button className="primary" disabled={pending || staging} onClick={commit}>
          <Check />
          Apply changes
        </button>
      </div>
    </Modal>
  )
}

type Job = { error?: string; message: string; percent: number }
export function Import({
  p,
  save,
  split,
  close,
  load,
  tab,
  useAudio,
}: Common & { split: boolean; load: (id: string) => Promise<void>; tab: boolean; useAudio?: () => void }) {
  const [youtube, yt] = useState(tab),
    [url, link] = useState(p.video ? 'https://youtu.be/' + p.video : '')
  const [file, pick] = useState<File>(),
    input = useRef<HTMLInputElement>(null)
  const [progress, progressTo] = useState<Job | null>(null),
    [error, warn] = useState('')
  const [proposal, propose] = useState<{
    tempi: number[]
    tuning: number[]
    meters: { meter: string; first: number }[]
  }>()
  const [checking, check] = useState(false)
  const [sample, sampleTo] = useState('')
  useEffect(() => {
    propose(undefined)
    sampleTo('')
    if (!file) return
    const u = URL.createObjectURL(file)
    sampleTo(u)
    return () => URL.revokeObjectURL(u)
  }, [file])
  async function begin(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    warn('')
    try {
      const data = new FormData(e.currentTarget)
      data.set('align', data.has('align') ? 'true' : 'false')
      const id = youtube ? videoId(url) : ''
      if (youtube && !file) {
        if (await save({ ...p, video: id, offset: Number(data.get('offset') || 0) })) close()
        return
      }
      if (!file) throw Error('Choose an audio file to transcribe.')
      data.set('file', file)
      data.set('title', file.name.replace(/\.[^.]+$/, '').slice(0, 120) || 'Untitled aria')
      data.set('video', id)
      progressTo({ percent: 0, message: 'Opening file' })
      const result = await json<{ id: string }>('import', { method: 'POST', body: data })
      while (true) {
        await new Promise((resolve) => setTimeout(resolve, 550))
        const job = await json<Job>('jobs/' + result.id)
        if (job.error) throw Error(job.error)
        progressTo(job)
        if (job.percent === 100) break
      }
      await load(result.id)
    } catch (err) {
      progressTo(null)
      warn((err as Error).message)
    }
  }
  return (
    <Modal title={progress ? 'Transcribing aria' : 'Import audio'} close={progress ? undefined : close}>
      {progress ? (
        <div className="modal-body processing">
          <LoaderCircle className="spin" size={33} />
          <h3>{progress.message}</h3>
          <progress max="100" value={progress.percent} />
          <p>{progress.percent}% · Processing locally</p>
        </div>
      ) : (
        <form onSubmit={begin}>
          <div className="modal-body fields">
            <div className="tabs">
              <button type="button" className={!youtube ? 'active' : ''} onClick={() => yt(false)}>
                Local file
              </button>
              <button type="button" className={youtube ? 'active' : ''} onClick={() => yt(true)}>
                YouTube sync
              </button>
            </div>
            {youtube && (
              <>
                <div className="row">
                  <label style={{ flex: 3 }}>
                    YouTube URL
                    <input
                      type="url"
                      required
                      value={url}
                      placeholder="https://youtu.be/…"
                      onChange={(e) => link(e.target.value)}
                    />
                  </label>
                  <label>
                    Offset (s)
                    <input
                      name="offset"
                      type="number"
                      min="-7200"
                      max="86400"
                      step=".01"
                      defaultValue={p.offset}
                    />
                  </label>
                </div>
                <p>
                  Video time equals score time plus the offset. A link adds playback to “{p.title}”. For a new
                  transcription, attach a matching local recording you may use. Scora processes the file
                  locally and switches to local audio if the video fails.
                </p>
                {p.video && !file && useAudio && (
                  <button
                    type="button"
                    className="outlined"
                    title="Close the player and keep the saved link and current position"
                    onClick={() => {
                      useAudio()
                      close()
                    }}
                  >
                    <FileAudio /> Use local audio
                  </button>
                )}
              </>
            )}
            <input
              ref={input}
              type="file"
              hidden
              accept="audio/*,video/*,.mp4,.mov,.webm,.m4a,.aiff,.wav,.flac,.mp3,.ogg"
              onChange={(e) => pick(e.target.files?.[0])}
            />
            <button
              className="drop"
              type="button"
              onClick={() => input.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault()
                pick(e.dataTransfer.files[0])
              }}
            >
              {file ? <FileAudio /> : <CloudUpload />}
              <strong>
                {file
                  ? file.name
                  : youtube
                    ? 'Attach matching local audio (optional)'
                    : 'Choose audio or drop a file here'}
              </strong>
              <span>WAV, MP3, M4A, AIFF, OGG, FLAC or a local video</span>
            </button>
            {(!youtube || file) && (
              <>
                <div className="row">
                  <KeySelect initial="D minor" />
                  <label>
                    Meter
                    <select name="meter">
                      {['4/4', '3/4', '2/4', '6/8'].map((m) => (
                        <option key={m}>{m}</option>
                      ))}
                    </select>
                  </label>
                  <Tuning initial={440} />
                </div>
                <div className="row">
                  <label>
                    Tempo · quarter notes per min
                    <input
                      type="number"
                      min="25"
                      max="240"
                      step=".1"
                      name="bpm"
                      placeholder="Detect automatically"
                    />
                  </label>
                  <label>
                    Quantize to
                    <select name="step" defaultValue="2">
                      <option value="1">Sixteenths</option>
                      <option value="2">Eighths</option>
                      <option value="4">Quarters</option>
                    </select>
                  </label>
                </div>
                <details>
                  <summary>Preview tempo, tuning and downbeats</summary>
                  {file && (
                    <button
                      type="button"
                      className="outlined"
                      disabled={checking}
                      onClick={async () => {
                        const body = new FormData()
                        body.set('file', file)
                        check(true)
                        warn('')
                        try {
                          propose(
                            await json<NonNullable<typeof proposal>>('grid-preview', { method: 'POST', body })
                          )
                        } catch (err) {
                          warn((err as Error).message)
                        } finally {
                          check(false)
                        }
                      }}
                    >
                      {checking ? 'Listening locally…' : 'Analyze first minute'}
                    </button>
                  )}
                  {proposal && (
                    <p>
                      Try {proposal.tempi.join(' / ')} BPM and A4 at {proposal.tuning.join(' / ')} Hz.
                      Possible downbeats{' '}
                      {proposal.meters.map((m) => m.meter + ' at ' + m.first + 's').join(', ')}. Confirm by
                      ear before entering values above.
                    </p>
                  )}
                  {sample && <audio controls preload="metadata" src={sample} style={{ width: '100%' }} />}
                  <div className="row">
                    <label>
                      First bar (s)
                      <input type="number" min="0" step=".001" name="first" placeholder="Auto" />
                    </label>
                    <label>
                      Later bar
                      <input type="number" min="2" name="checkpoint" placeholder="Optional" />
                    </label>
                    <label>
                      At time (s)
                      <input type="number" min="0" step=".001" name="seconds" />
                    </label>
                  </div>
                </details>
                <label className="check">
                  <input name="align" type="checkbox" defaultChecked />
                  Align beats to recorded attacks
                </label>
                <label className="check">
                  <input name="split" type="checkbox" disabled={!split} defaultChecked={split} />
                  Separate voice and ensemble with Demucs
                </label>
                <p>
                  {split
                    ? 'Basic Pitch estimates notes locally. String and bass assignments are approximate. Verify the figures against the recording.'
                    : 'Basic Pitch will analyze the mix. Run setup to enable Demucs separation.'}
                </p>
              </>
            )}
            {error && <p className="error">{error}</p>}
          </div>
          <div className="actions">
            {youtube && p.video && (
              <button
                type="button"
                className="remove"
                onClick={async () => {
                  if (await save({ ...p, video: '', offset: 0 })) close()
                }}
              >
                Unlink video
              </button>
            )}
            <button type="button" onClick={close}>
              Cancel
            </button>
            <button className="primary">{youtube && !file ? 'Link to this score' : 'Transcribe'}</button>
          </div>
        </form>
      )}
    </Modal>
  )
}
