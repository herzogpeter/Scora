import { flushSync } from 'react-dom'
import {
  lazy,
  Suspense,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from 'react'
import {
  ChevronLeft,
  ChevronRight,
  Undo2,
  Redo2,
  Plus,
  X,
  ArrowLeft,
  Trash2,
  Save,
  WandSparkles,
  ShieldCheck,
} from 'lucide-react'
import { colors, clamp, request, send } from './model'
import { lengthOf, type EnsembleScore, type EnsembleNote, type Track, type Measure } from './ensembleTypes'
import { EnsembleSheet, pitchName } from './EnsembleSheet'
import './ensemble.css'
import { double, extract, section } from './ensembleSections'
import { SamplePanel } from './SamplePanel'
import { loadSamples } from './sampleLibrary'
import { correctTie, tieIndex } from './ensembleTies'
import { DraftDesk } from './DraftDesk'
import { EnsembleAssist } from './EnsembleAssist'
import { barAt } from './passageTiming'
import { EnsembleRhythm } from './EnsembleRhythm'
import './phraseAssist.css'
import type { Selection, Overlay } from './phraseChanges'

const PassageMenu = lazy(() => import('./PhraseAssist').then((m) => ({ default: m.PassageMenu })))
const PhraseAssist = lazy(() => import('./PhraseAssist').then((m) => ({ default: m.PhraseAssist })))

export type EnsembleContext = {
  fix?: (range: Selection) => void
  passage?: Selection
  score: EnsembleScore
  index: number
  revision: number
  dirty: boolean
  replace: (score: EnsembleScore) => void
  reviewing?: boolean
  playhead?: (quarter: number | null) => void
  passageTime?: RefObject<((seconds: number | null) => void) | null>
  update: (score: EnsembleScore) => void
  go: (index: number) => void
  select: (track: string, id?: string) => void
  openNotes: (index: number, track: string, id: string | null) => void
  track: Track
  note?: EnsembleNote
  warn: (message: string) => void
}
type Render = (ctx: EnsembleContext) => ReactNode
type Props = {
  initial: EnsembleScore
  onExit: () => void
  onSave: (p: EnsembleScore) => Promise<EnsembleScore>
  toolbar?: Render
  belowToolbar?: Render
  review?: Render
}

export function Numeric({
  value,
  set,
  min,
  max,
  step = 1,
  label,
}: {
  value: number
  set: (v: number) => void
  min: number
  max: number
  step?: number
  label: string
}) {
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (ref.current) ref.current.value = String(+value.toFixed(6))
  }, [value])
  return (
    <label>
      {label}
      <input
        aria-label={label || 'Bar number'}
        type="number"
        ref={ref}
        min={min}
        max={max}
        step={step}
        defaultValue={+value.toFixed(6)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.currentTarget.blur()
        }}
        onBlur={(e) => {
          const v = e.target.valueAsNumber
          e.target.value = String(+value.toFixed(6))
          if (Number.isFinite(v) && v !== +value.toFixed(6))
            set(clamp(step === 1 ? Math.round(v) : v, min, max))
        }}
      />
    </label>
  )
}
const tuning = [64, 59, 55, 50, 45, 40]
const uid = () => crypto.randomUUID()
function saveFile(blob: Blob, name: string) {
  const native = (window as any).webkit?.messageHandlers?.scoraExport
  if (native) {
    const reader = new FileReader()
    reader.onload = () => native.postMessage({ name, payload: String(reader.result).split(',')[1] })
    reader.readAsDataURL(blob)
  } else {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = name
    a.click()
    window.setTimeout(() => URL.revokeObjectURL(a.href), 4000)
  }
}

function InstrumentEvidence({
  note,
  tracks,
  move,
}: {
  note: EnsembleNote
  tracks: Track[]
  move: (staff: string) => void
}) {
  const choices = (note.alternatives ?? [])
    .flatMap(({ track, support }) => {
      const staff = tracks.find((t) => t.id === track)
      return staff ? [{ staff, support }] : []
    })
    .sort((a, b) => b.support - a.support)
    .slice(0, 4)
  if (!choices.length) return null
  return (
    <section className="ens-evidence" aria-label="Instrument evidence">
      <h3>Instrument evidence</h3>
      {choices.map(({ staff, support }) => {
        const active = note.track === staff.id
        const percent = Math.round(support * 100) + '%'
        return (
          <button
            type="button"
            key={staff.id}
            disabled={active}
            aria-current={active ? 'true' : undefined}
            aria-label={(active ? 'Current staff · ' : 'Move and pin to ') + staff.name}
            onClick={() => move(staff.id)}
            title={staff.name + ' · ' + percent + ' relative support'}
          >
            <span>{staff.name}</span>
            <i aria-hidden="true">
              <i style={{ width: percent }} />
            </i>
            <b>{percent}</b>
          </button>
        )
      })}
      <small>Relative model support only. Choose a staff to move and pin this note.</small>
    </section>
  )
}

export function Ensemble({ initial, onExit, onSave, toolbar, belowToolbar, review }: Props) {
  useEffect(() => {
    void loadSamples().catch(() => {})
  }, [])
  const [score, setScore] = useState(initial),
    [saved, setSaved] = useState(initial)
  const [past, setPast] = useState<EnsembleScore[]>([]),
    [future, setFuture] = useState<EnsembleScore[]>([])
  const [cursor, setCursor] = useState(0),
    [part, setPart] = useState(initial.tracks[0].id)
  const [selected, setSelected] = useState(''),
    [panel, setPanel] = useState('Notes')
  const [error, warn] = useState(''),
    [busy, setBusy] = useState(false),
    [highlight, highlightLow] = useState(true)
  const [work, edit] = useState<Selection>()
  const [menu, point] = useState<{ x: number; y: number }>()
  const [overlay, preview] = useState<Overlay>()
  const launcher = useRef<HTMLButtonElement>(null)
  const [notice, notify] = useState('')
  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => notify(''), 5000)
    return () => clearTimeout(timer)
  }, [notice])
  const index = clamp(cursor, 0, score.bars.length - 1),
    bar = score.bars[index],
    length = lengthOf(bar.meter)
  const note = bar.notes.find((n) => n.id === selected)
  const ties = useMemo(() => tieIndex(score.bars), [score.bars])
  const chain = ties.get(selected)
  const [linkTie, setLinkTie] = useState(false)
  useEffect(() => setLinkTie(false), [selected])
  const track = score.tracks.find((t) => t.id === (note?.track ?? part)) ?? score.tracks[0]
  const notes = bar.notes
    .filter((n) => n.track === track.id)
    .sort((a, b) => a.start - b.start || a.pitch - b.pitch)
  const [pending, draft] = useState(false)
  const dirty = score !== saved || pending
  const latestSave = useRef(save)
  useLayoutEffect(() => {
    latestSave.current = save
    const host = window as Window & { __scoraDirty?: boolean }
    host.__scoraDirty = dirty
    return () => {
      host.__scoraDirty = false
    }
  })
  function update(next: EnsembleScore) {
    if (next === score) return
    edit(undefined)
    preview(undefined)
    setPast((items) => [...items.slice(-79), score])
    setFuture([])
    setScore(next)
    warn('')
  }
  function replace(next: EnsembleScore) {
    setCursor(barAt(next, bar.start))
    setSelected('')
    update(next)
  }
  function undo(redo = false) {
    const source = redo ? future : past
    if (!source.length) return
    edit(undefined)
    preview(undefined)
    notify('')
    const next = source.at(-1)!
    ;(redo ? setFuture : setPast)(source.slice(0, -1))
    ;(redo ? setPast : setFuture)((stack) => [...stack, score])
    if (score.bars.length !== next.bars.length || next.bars[index]?.start !== bar.start) {
      setCursor(barAt(next, bar.start))
      setSelected('')
    }
    setScore(next.revision === saved.revision ? next : { ...next, revision: saved.revision })
    warn('')
  }
  function go(i: number) {
    if (work && work.action !== 'versions' && (i < work.index || i >= work.index + work.count)) closeFix()
    setCursor(clamp(i, 0, score.bars.length - 1))
    setSelected('')
  }
  function closeFix(message = '') {
    point(undefined)
    edit(undefined)
    preview(undefined)
    notify(message)
    requestAnimationFrame(() => launcher.current?.focus({ preventScroll: true }))
  }
  function fix(selection: Selection) {
    window.dispatchEvent(new CustomEvent('scora-play', { detail: 'seek' }))
    point(undefined)
    notify('')
    preview(undefined)
    edit(selection)
    setCursor(selection.index)
    setSelected('')
  }
  function select(id: string, n = '') {
    setPart(id)
    setSelected(n)
    setPanel(n ? 'Notes' : 'Parts')
  }
  function openNotes(index: number, track: string, id: string | null) {
    go(index)
    setPart(track)
    setSelected(id ?? '')
    setPanel('Notes')
  }
  function changeBar(change: Partial<Measure>) {
    const bars = score.bars.slice()
    bars[index] = { ...bar, ...change }
    update({ ...score, bars })
  }
  function changeNote(changes: Partial<EnsembleNote>) {
    if (!note) return
    const n = { ...note, locked: true, ...changes }
    if (
      n.start + n.duration > length + 1e-6 ||
      n.start + n.offset < 0 ||
      n.start + n.offset >= length ||
      n.offset >= n.duration ||
      n.tuplet === 1
    )
      return warn('Keep the note inside the bar. Use 0 for ordinary timing, or 2–32 for a tuplet.')
    if (changes.pitch !== undefined || changes.cents !== undefined) n.alternatives = []
    if (changes.track || (changes.pitch !== undefined && changes.fret === undefined)) {
      n.string = null
      n.fret = null
    }
    if (
      linkTie &&
      chain &&
      (n.pitch !== note.pitch || n.track !== note.track || n.voice !== note.voice || n.cents !== note.cents)
    ) {
      try {
        update(correctTie(score, note, n, chain))
        setPart(n.track)
      } catch (e) {
        warn((e as Error).message)
      }
      return
    }
    setPart(n.track)
    changeBar({ notes: bar.notes.map((m) => (m.id === n.id ? n : m)) })
  }
  function changeTrack(changes: Partial<Track>) {
    update({ ...score, tracks: score.tracks.map((t) => (t.id === track.id ? { ...track, ...changes } : t)) })
  }
  function addTrack() {
    const id = uid()
    const t: Track = {
      id,
      name: 'Part ' + (score.tracks.length + 1),
      family: 'other',
      clef: 'treble',
      program: 0,
      low: 0,
      high: 127,
      transpose: 0,
      strings: [],
    }
    update({ ...score, tracks: [...score.tracks, t] })
    select(id)
  }
  function removeTrack() {
    if (score.tracks.length < 2) return
    const tracks = score.tracks.filter((t) => t.id !== track.id)
    const bars = score.bars.map((b) => ({
      ...b,
      notes: b.notes
        .filter((n) => n.track !== track.id)
        .map((n) =>
          n.alternatives?.some((a) => a.track === track.id)
            ? { ...n, alternatives: n.alternatives.filter((a) => a.track !== track.id) }
            : n
        ),
    }))
    update({ ...score, tracks, bars })
    select(tracks[0].id)
  }
  function addNote(chord = false) {
    const at = chord && note ? note.start : notes.reduce((v, n) => Math.max(v, n.start + n.duration), 0)
    const start = at >= length - 1e-6 ? 0 : at
    const pitch = clamp(
      chord && note ? note.pitch + 4 : track.family === 'drums' ? 36 : track.clef === 'bass' ? 48 : 60,
      track.low,
      track.high
    )
    const n: EnsembleNote = {
      id: uid(),
      track: track.id,
      start,
      duration: Math.min(chord && note ? note.duration : 1, length - start),
      pitch,
      voice: note?.voice ?? 1,
      velocity: 80,
      locked: true,
      tie: false,
      cents: 0,
      lyric: '',
      tuplet: 0,
      offset: 0,
      technique: '',
      confidence: null,
      string: null,
      fret: null,
    }
    changeBar({ notes: [...bar.notes, n] })
    select(track.id, n.id)
  }
  function removeNote() {
    if (!note) return
    changeBar({ notes: bar.notes.filter((n) => n.id !== note.id) })
    setSelected('')
  }
  function addBar() {
    const last = score.bars.at(-1)!
    const next = {
      ...last,
      protected: undefined,
      notes: [],
      chords: [],
      section: '',
      start: last.end,
      end: last.end + (60 * lengthOf(last.meter)) / last.bpm,
    }
    update({ ...score, bars: [...score.bars, next] })
    setCursor(score.bars.length)
    setSelected('')
  }
  async function save() {
    if (!dirty || busy) return
    setBusy(true)
    try {
      const result = await onSave({ ...score, revision: saved.revision })
      setSaved(result)
      setScore((cur) => (cur === score ? result : cur))
      warn('')
    } catch (e) {
      warn((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  async function download(value: string) {
    const [ext, scope = 'all'] = value.split('/')
    const output = extract(score, track, scope)
    try {
      warn('')
      const blob =
        ext === 'json'
          ? new Blob([JSON.stringify({ ...score, revision: saved.revision }, null, 2)], {
              type: 'application/json',
            })
          : await (await request('ensemble/export/' + ext, send(output))).blob()
      saveFile(blob, output.title.replace(/[\\/:*?"<>|]/g, '-') + '.' + ext)
    } catch (e) {
      warn((e as Error).message)
    }
  }
  const passageTime = useRef<((seconds: number | null) => void) | null>(null)
  const marker = useRef<SVGLineElement>(null)
  function playhead(q: number | null) {
    const line = marker.current
    if (!line) return
    line.style.visibility = q == null ? 'hidden' : 'visible'
    const x = 203 + ((Number(line.dataset.width) - 247) * (q ?? 0)) / length
    line.setAttribute('transform', 'translate(' + x + ',0)')
  }
  const ctx = {
    fix,
    passage: work?.action === 'versions' ? undefined : work,
    replace,
    revision: saved.revision,
    dirty,
    playhead,
    passageTime,
    score,
    index,
    track,
    note,
    go,
    select,
    openNotes,
    update,
    warn,
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.defaultPrevented || menu || document.querySelector('.ens-reading-dialog[open]')) return
      if (work && e.key === 'Escape') {
        e.preventDefault()
        closeFix()
        return
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        flushSync(() => (document.activeElement as HTMLElement)?.blur())
        void latestSave.current()
        return
      }
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLSelectElement ||
        e.target instanceof HTMLTextAreaElement
      )
        return
      if (score.audio && !work && e.shiftKey && e.key === 'F10') {
        e.preventDefault()
        const rect = launcher.current!.getBoundingClientRect()
        point({ x: rect.left, y: rect.bottom })
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') {
        e.preventDefault()
        undo(e.shiftKey)
      } else if (e.key === 'ArrowLeft') go(index - 1)
      else if (e.key === 'ArrowRight') go(index + 1)
      else if (!work && e.key === 'Delete' && note) removeNote()
    }
    function protect(e: BeforeUnloadEvent) {
      if (dirty) e.preventDefault()
    }
    window.addEventListener('keydown', key)
    window.addEventListener('beforeunload', protect)
    return () => {
      window.removeEventListener('keydown', key)
      window.removeEventListener('beforeunload', protect)
    }
  })
  const [leave, confirmLeave] = useState(false)
  return (
    <div
      className="ens"
      onInputCapture={(e) => {
        if (
          e.target instanceof HTMLInputElement &&
          e.target.type === 'number' &&
          e.target.closest('.ens-panel') &&
          !e.target.closest('.ens-rhythm, .astra')
        )
          draft(true)
      }}
      onBlurCapture={() => draft(false)}
    >
      <header>
        <button onClick={() => (dirty ? confirmLeave(true) : onExit())} disabled={busy} className="ens-quiet">
          <ArrowLeft /> Library
        </button>
        <i className="divider" />
        <input
          className="ens-title"
          aria-label="Score title"
          value={score.title}
          maxLength={160}
          onChange={(e) => update({ ...score, title: e.target.value })}
        />
        <small role="status">{busy ? 'Saving…' : dirty ? 'Unsaved changes' : 'Saved locally'}</small>
        <button className="primary" disabled={!dirty || busy} onClick={save}>
          <Save />
          Save
        </button>
        <select
          className="ens-export"
          aria-label="Export ensemble"
          value=""
          onChange={(e) => void download(e.target.value)}
        >
          <option value="" disabled>
            Export
          </option>
          <option value="json">Score JSON</option>
          <option value="mid">MIDI</option>
          <option value="musicxml">MusicXML</option>
          <option value="ly">LilyPond</option>
          {score.tracks.length > 1 && (
            <optgroup label={'Staff · ' + track.name}>
              <option value="mid/staff">Staff MIDI</option>
              <option value="musicxml/staff">Staff MusicXML</option>
              <option value="ly/staff">Staff LilyPond</option>
            </optgroup>
          )}
          {score.tracks.some((t) => t.id !== track.id && section(t) === section(track)) && (
            <optgroup label={'Section · ' + section(track)}>
              <option value="mid/section">Section MIDI</option>
              <option value="musicxml/section">Section MusicXML</option>
              <option value="ly/section">Section LilyPond</option>
            </optgroup>
          )}
        </select>
      </header>
      {leave && (
        <div className="ens-error">
          Leave without saving?
          <button className="outlined end" onClick={() => confirmLeave(false)}>
            Keep editing
          </button>
          <button className="outlined" onClick={onExit}>
            Discard changes
          </button>
        </div>
      )}
      {error && (
        <div className="ens-error" role="alert">
          {error}
          <button className="icon end" aria-label="Dismiss" onClick={() => warn('')}>
            <X />
          </button>
        </div>
      )}
      <div className="ens-bar">
        <button
          className="icon"
          aria-label="Previous bar"
          disabled={index === 0}
          onClick={() => go(index - 1)}
        >
          <ChevronLeft />
        </button>
        <span>Bar</span>
        <Numeric
          key={index}
          label=""
          value={index + 1}
          min={1}
          max={score.bars.length}
          set={(i) => go(i - 1)}
        />
        <small>/ {score.bars.length}</small>
        <button
          className="icon"
          aria-label="Next bar"
          disabled={index + 1 === score.bars.length}
          onClick={() => go(index + 1)}
        >
          <ChevronRight />
        </button>
        <button
          aria-label="Append bar"
          className="icon"
          title="Append bar"
          onClick={addBar}
          disabled={score.audio || score.bars.length >= 4000}
        >
          <Plus />
        </button>
        <i className="divider" />
        <button
          aria-label="Undo"
          className="icon"
          title="Undo"
          disabled={!past.length}
          onClick={() => undo()}
        >
          <Undo2 />
        </button>
        <button
          aria-label="Redo"
          className="icon"
          title="Redo"
          disabled={!future.length}
          onClick={() => undo(true)}
        >
          <Redo2 />
        </button>
        {toolbar?.(ctx)}
        <small className="end ens-optional">
          {bar.key} · {bar.meter} · ♩ = {Number(bar.bpm.toFixed(1))}
        </small>
      </div>
      {belowToolbar?.(ctx)}
      <div className={'ens-layout' + (work ? ' fixing' : '')}>
        <div
          className="ens-page"
          onContextMenu={(e) => {
            if (!score.audio || work) return
            e.preventDefault()
            point({ x: e.clientX, y: e.clientY })
          }}
        >
          <div className="ens-heading">
            <h1>{bar.section || score.title}</h1>
            <div className="fix-tools">
              {bar.protected && <ShieldCheck size={17} aria-label="Protected bar" />}
              {!score.audio && bar.protected && !work && (
                <button className="fix-launch" onClick={() => fix({ index, count: 1, action: 'protect' })}>
                  Remove protection
                </button>
              )}
              <span>
                Bar {index + 1} · {bar.meter}
              </span>
              {score.audio && !work && (
                <button
                  ref={launcher}
                  className="fix-launch"
                  title="Fix this bar or choose a passage. Right-click the score for shortcuts."
                  onClick={() => fix({ index, count: 1, action: 'review' })}
                >
                  <WandSparkles /> Fix passage
                </button>
              )}
            </div>
          </div>
          <EnsembleSheet
            bar={overlay?.score.bars[index] ?? bar}
            markers={overlay?.markers}
            tracks={score.tracks}
            current={track.id}
            selected={note?.id}
            select={work ? (staff) => setPart(staff) : select}
            marker={marker}
            highlight={highlight}
          />
        </div>
        {menu && (
          <Suspense fallback={null}>
            <PassageMenu
              pos={menu}
              cancel={() => {
                point(undefined)
                launcher.current?.focus()
              }}
              choose={(action, focus) => fix({ action, focus, index, count: 1 })}
            />
          </Suspense>
        )}
        {work ? (
          <Suspense fallback={<small role="status">Opening passage…</small>}>
            <PhraseAssist
              key={work.index + '-' + work.action}
              ctx={ctx}
              selection={work}
              close={closeFix}
              preview={preview}
            />
          </Suspense>
        ) : (
          <div className="ens-aside">
            <div className="ens-tabs" role="tablist">
              {['Notes', 'Parts', 'Rhythm', ...(review ? ['Review'] : []), 'Assist'].map((p) => (
                <button key={p} role="tab" aria-selected={panel === p} onClick={() => setPanel(p)}>
                  {p}
                </button>
              ))}
            </div>
            <div className="ens-panel" role="tabpanel">
              {review && (
                <div hidden={panel !== 'Review'} className="ens-review-holder">
                  {review({
                    ...ctx,
                    reviewing: panel === 'Review',
                    select: (staff, id) => {
                      setPart(staff)
                      setSelected(id ?? '')
                    },
                  })}
                </div>
              )}
              {panel === 'Assist' && (
                <EnsembleAssist
                  ctx={{
                    ...ctx,
                    select: (staff, id) => {
                      setPart(staff)
                      setSelected(id ?? '')
                    },
                  }}
                />
              )}
              {panel === 'Rhythm' && <EnsembleRhythm ctx={ctx} />}
              {panel === 'Notes' && score.audio && (
                <DraftDesk
                  ties={ties}
                  ctx={ctx}
                  rhythm={() => setPanel('Rhythm')}
                  closer={() => setPanel('Assist')}
                />
              )}
              {(panel === 'Parts' || panel === 'Notes') && (
                <>
                  <label>
                    {note && panel === 'Notes' ? 'Move note to staff' : 'Staff'}
                    <select
                      aria-label="Staff"
                      value={track.id}
                      onChange={(e) => {
                        if (note && panel === 'Notes') changeNote({ track: e.target.value })
                        else {
                          setPart(e.target.value)
                          setSelected('')
                        }
                      }}
                    >
                      {score.tracks.map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  {panel === 'Notes' ? (
                    <>
                      <div className="ens-row">
                        <button className="outlined" onClick={() => addNote()}>
                          <Plus /> Add note
                        </button>
                        <button
                          className="outlined"
                          disabled={!note}
                          onClick={() => addNote(true)}
                          title="Add a tone at the selected onset"
                        >
                          <Plus /> Chord tone
                        </button>
                      </div>
                      {note ? (
                        <div className="ens-fields" key={note.id}>
                          <h2>
                            <i
                              className="ens-swatch"
                              style={{ background: colors[score.tracks.indexOf(track) % 4] }}
                            />
                            {pitchName(note.pitch)}
                            {note.confidence != null && (
                              <small>{Math.round(note.confidence * 100)}% estimate</small>
                            )}
                            <button
                              className="icon end danger"
                              title="Delete note"
                              aria-label="Delete note"
                              onClick={removeNote}
                            >
                              <Trash2 />
                            </button>
                          </h2>
                          {chain &&
                            (chain.at(-1)!.note.tie ? (
                              <small role="alert">
                                Unmatched tie. Check the next note before changing this fragment.
                              </small>
                            ) : (
                              <div className="ens-reading">
                                <label className="ens-check">
                                  <input
                                    type="checkbox"
                                    checked={linkTie}
                                    onChange={(e) => setLinkTie(e.target.checked)}
                                  />
                                  Edit whole tie · {chain.length} fragments
                                </label>
                                <small>
                                  {linkTie
                                    ? 'Pitch, cents, voice and staff changes will update and pin all fragments, including any existing pins.'
                                    : 'Editing a single fragment can break the tie.'}
                                </small>
                              </div>
                            ))}
                          <InstrumentEvidence
                            note={note}
                            tracks={score.tracks}
                            move={(track) => changeNote({ track })}
                          />
                          {track.family !== 'drums' && score.tracks.length > 1 && (
                            <label>
                              Double this note on
                              <select
                                value=""
                                onChange={(e) => {
                                  const target = score.tracks.find((t) => t.id === e.target.value)
                                  if (!target) return
                                  try {
                                    const { changed, added } = double(score, index, note, target)
                                    update(changed)
                                    select(target.id, added.id)
                                  } catch (error) {
                                    warn((error as Error).message)
                                  }
                                }}
                              >
                                <option value="" disabled>
                                  Choose another staff…
                                </option>
                                {score.tracks
                                  .filter((t) => t.id !== track.id && t.family !== 'drums')
                                  .map((t) => (
                                    <option key={t.id} value={t.id}>
                                      {t.name}
                                    </option>
                                  ))}
                              </select>
                            </label>
                          )}
                          <div className="ens-row thirds">
                            <Numeric
                              label="MIDI pitch"
                              value={note.pitch}
                              min={0}
                              max={127}
                              set={(pitch) => changeNote({ pitch })}
                            />
                            <Numeric
                              label="Cents"
                              value={note.cents}
                              min={-100}
                              max={100}
                              step={0.5}
                              set={(cents) => changeNote({ cents })}
                            />
                            <Numeric
                              label="Voice"
                              value={note.voice}
                              min={1}
                              max={128}
                              set={(voice) => changeNote({ voice })}
                            />
                          </div>
                          <div className="ens-row">
                            <Numeric
                              label="Start · quarters"
                              min={0}
                              max={length - note.duration}
                              step={0.25}
                              value={note.start}
                              set={(start) => changeNote({ start })}
                            />
                            <Numeric
                              label="Length · quarters"
                              min={0.001}
                              max={length - note.start}
                              step={0.25}
                              value={note.duration}
                              set={(duration) => changeNote({ duration })}
                            />
                            <Numeric
                              label="Velocity"
                              value={note.velocity}
                              min={1}
                              max={127}
                              set={(velocity) => changeNote({ velocity })}
                            />
                            <Numeric
                              label="Onset offset"
                              value={note.offset}
                              min={-1}
                              max={1}
                              step={0.01}
                              set={(offset) => changeNote({ offset })}
                            />
                          </div>
                          <div className="ens-row">
                            <Numeric
                              label="Tuplet group"
                              min={0}
                              max={32}
                              value={note.tuplet}
                              set={(tuplet) => changeNote({ tuplet })}
                            />
                            <label>
                              Technique
                              <input
                                maxLength={160}
                                placeholder={track.family === 'piano' ? 'pedal' : 'Legato…'}
                                title={
                                  track.family === 'piano'
                                    ? 'Enter “pedal” to sustain both hands for the written length of this note.'
                                    : undefined
                                }
                                value={note.technique}
                                onChange={(e) => changeNote({ technique: e.target.value })}
                              />
                            </label>
                          </div>
                          {track.family === 'piano' && (
                            <small>
                              Enter “pedal” in Technique to sustain both hands for this note’s written length.
                            </small>
                          )}
                          <small>
                            Tuplet size 2–32. Set the actual start and length in quarter units. Use 0 for
                            regular notes.
                          </small>
                          {track.strings.length > 0 && (
                            <>
                              <div className="ens-row">
                                <label>
                                  String
                                  <select
                                    value={note.string ?? 0}
                                    onChange={(e) => {
                                      const target = Number(e.target.value)
                                      changeNote({
                                        string: target || null,
                                        fret: target ? note.pitch - track.strings[target - 1] : null,
                                      })
                                    }}
                                  >
                                    <option value={0}>Automatic</option>
                                    {track.strings.map((p, i) => (
                                      <option
                                        key={i}
                                        value={i + 1}
                                        disabled={note.pitch - p < 0 || note.pitch - p > 48}
                                      >
                                        {i + 1} · {pitchName(p)}
                                      </option>
                                    ))}
                                  </select>
                                </label>
                                {note.string !== null && (
                                  <Numeric
                                    label="Fret"
                                    min={0}
                                    max={Math.min(48, 127 - track.strings[note.string - 1])}
                                    value={note.fret ?? 0}
                                    set={(fret) =>
                                      changeNote({ fret, pitch: track.strings[note.string! - 1] + fret })
                                    }
                                  />
                                )}
                              </div>
                              <small>
                                Choose a playable string before editing the fret. A fret change moves the
                                sounding pitch.
                              </small>
                            </>
                          )}
                          <label>
                            Lyric
                            <input
                              maxLength={160}
                              value={note.lyric}
                              onChange={(e) => changeNote({ lyric: e.target.value })}
                            />
                          </label>
                          <div className="ens-stack">
                            <label className="ens-check">
                              <input
                                type="checkbox"
                                checked={note.tie}
                                onChange={(e) => changeNote({ tie: e.target.checked })}
                              />
                              Tie forward
                            </label>
                            <label className="ens-check">
                              <input
                                type="checkbox"
                                checked={note.locked}
                                onChange={(e) => changeNote({ locked: e.target.checked })}
                              />
                              Pinned
                            </label>
                          </div>
                        </div>
                      ) : (
                        <small>
                          Select a note in the score or list to edit it. Positions start at zero. Simultaneous
                          pitches form a chord.
                        </small>
                      )}
                      <hr />
                      <h3>
                        Bar {index + 1} · {track.name}
                      </h3>
                      <div className="ens-event-list">
                        {notes.map((n) => (
                          <button
                            key={n.id}
                            className="ens-entry"
                            aria-pressed={note === n}
                            onClick={() => select(track.id, n.id)}
                          >
                            <strong>{pitchName(n.pitch)}</strong>
                            <span>{n.lyric}</span>
                            <small className="end">
                              {+n.start.toFixed(3)} + {+n.duration.toFixed(3)} · v{n.voice}
                            </small>
                          </button>
                        ))}
                        {!notes.length && <small>Full-bar rest</small>}
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="ens-row">
                        <button className="outlined" disabled={score.tracks.length >= 64} onClick={addTrack}>
                          <Plus />
                          Add staff
                        </button>
                        <button
                          className="outlined danger"
                          disabled={score.tracks.length <= 1}
                          title="Remove staff and notes · Undo to restore"
                          onClick={removeTrack}
                        >
                          <Trash2 />
                          Remove
                        </button>
                      </div>
                      <label>
                        Instrument name
                        <input
                          maxLength={160}
                          value={track.name}
                          onChange={(e) => changeTrack({ name: e.target.value })}
                        />
                      </label>
                      <div className="ens-row">
                        <label>
                          Family
                          <select
                            value={track.family}
                            onChange={(e) => changeTrack({ family: e.target.value as Track['family'] })}
                          >
                            {[
                              'voice',
                              'strings',
                              'woodwind',
                              'brass',
                              'piano',
                              'guitar',
                              'bass',
                              'drums',
                              'synth',
                              'other',
                            ].map((f) => (
                              <option key={f}>{f}</option>
                            ))}
                          </select>
                        </label>
                        <label>
                          Clef
                          <select
                            value={track.clef}
                            onChange={(e) =>
                              changeTrack({
                                clef: e.target.value as Track['clef'],
                                strings:
                                  e.target.value === 'tab' && !track.strings.length ? tuning : track.strings,
                              })
                            }
                          >
                            {['treble', 'alto', 'tenor', 'bass', 'percussion', 'tab'].map((c) => (
                              <option key={c}>{c}</option>
                            ))}
                          </select>
                        </label>
                        <Numeric
                          label="Low MIDI"
                          value={track.low}
                          min={0}
                          max={track.high}
                          set={(low) => changeTrack({ low })}
                        />
                        <Numeric
                          label="High MIDI"
                          value={track.high}
                          min={track.low}
                          max={127}
                          set={(high) => changeTrack({ high })}
                        />
                        <Numeric
                          label="GM program"
                          value={track.program}
                          min={0}
                          max={127}
                          set={(program) => changeTrack({ program })}
                        />
                        <Numeric
                          label="Transposition"
                          value={track.transpose}
                          min={-36}
                          max={36}
                          set={(transpose) => changeTrack({ transpose })}
                        />
                      </div>
                      <small>
                        General MIDI programs start at 0. Transposition is sounding pitch minus written pitch
                        in semitones.
                      </small>
                      <hr />
                      {(track.clef === 'tab' ||
                        track.strings.length > 0 ||
                        track.family === 'guitar' ||
                        track.family === 'bass') && (
                        <>
                          <label>
                            Open strings · high to low MIDI
                            <input
                              key={track.id + '_' + track.strings.join(',')}
                              defaultValue={track.strings.join(' ')}
                              placeholder="64 59 55 50 45 40"
                              onKeyDown={(e) => {
                                if (e.key === 'Enter') e.currentTarget.blur()
                              }}
                              onBlur={(e) => {
                                const raw = e.target.value.trim()
                                const strings = raw ? raw.split(/[ ,]+/).map(Number) : []
                                e.target.value = track.strings.join(' ')
                                if (
                                  strings.length > 16 ||
                                  (track.clef === 'tab' && !strings.length) ||
                                  strings.some((p) => !Number.isInteger(p) || p < 0 || p > 127)
                                )
                                  return warn(
                                    'Use up to 16 open-string MIDI numbers from 0 to 127. Tablature needs at least one.'
                                  )
                                if (strings.join(',') === track.strings.join(',')) return
                                if (
                                  score.bars.some((b) =>
                                    b.notes.some(
                                      (n) =>
                                        n.track === track.id &&
                                        n.string != null &&
                                        strings[n.string - 1] + n.fret! !== n.pitch
                                    )
                                  )
                                )
                                  return warn(
                                    'Some notes use the old tuning. Set their string to Automatic before retuning.'
                                  )
                                changeTrack({ strings })
                              }}
                            />
                          </label>
                        </>
                      )}
                      <Numeric
                        label="Concert A · Hz"
                        value={score.tuning}
                        min={300}
                        max={550}
                        step={0.1}
                        set={(v) => update({ ...score, tuning: v })}
                      />
                      <SamplePanel key={track.family + track.program} track={track} />
                    </>
                  )}
                </>
              )}
            </div>
          </div>
        )}
      </div>
      <div className="ens-status">
        {notice && (
          <span className="fix-notice" role="status">
            {notice}
          </span>
        )}
        <strong>{score.profile}</strong>
        <span>
          {score.tracks.length} {score.tracks.length === 1 ? 'staff' : 'staves'}
        </span>
        <span>
          {bar.notes.length} {bar.notes.length === 1 ? 'note' : 'notes'} in bar {index + 1}
        </span>
        <label className="ens-check end">
          <input type="checkbox" checked={highlight} onChange={(e) => highlightLow(e.target.checked)} />
          Highlight below 65%
        </label>
      </div>
    </div>
  )
}
