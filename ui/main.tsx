import { createRoot } from 'react-dom/client'
import { lazy, Suspense, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  AudioLines,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CloudCheck,
  Columns2,
  Download,
  FileAudio,
  FileCode2,
  FileMusic,
  Keyboard,
  Link2,
  LoaderCircle,
  Maximize,
  Minimize,
  Minus,
  Music2,
  Music4,
  PanelRight,
  Pause,
  PencilLine,
  Play,
  Plus,
  Redo2,
  Repeat,
  Rows2,
  Settings2,
  Settings,
  SkipBack,
  SkipForward,
  Sparkles,
  Undo2,
  Upload,
  Volume1,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react'
import '@fontsource-variable/inter'
import '@fontsource-variable/source-serif-4'
import '@fontsource-variable/source-serif-4/wght-italic.css'
import '@fontsource/ibm-plex-mono/latin-400.css'
import '@fontsource/bravura'
import './style.css'
import { Chart, Waveform } from './Chart'
import { Print } from './Print'
import { LocalPass } from './LocalPass'
import { Score } from './Score'
import { Inspector } from './Inspector'
import { Modal, Settings as ProjectSettings, Rules, Edit, Import } from './Dialogs'
import { sourceNames, useTransport, type Source } from './transport'
import {
  clamp,
  colors,
  json,
  names,
  request,
  send,
  time,
  type Flag,
  type Library,
  type Project,
  type Report,
  type Session,
} from './model'

const StudioLibrary = lazy(() => import('./StudioLibrary').then((m) => ({ default: m.StudioLibrary })))

function App() {
  const [session, set] = useState<Session>()
  const [library, lib] = useState<Library>({ items: [], split: false })
  const [error, warn] = useState('')
  const [instance, key] = useState(0)
  async function load(id?: string) {
    const list = await json<Library>('projects')
    const saved = localStorage.getItem('scora:last')
    const selected = id ?? list.items.find((item) => item.id === saved)?.id ?? 'study'
    const next = await json<Session>('project/' + selected)
    localStorage.setItem('scora:last', selected)
    lib(list)
    set(next)
    key((v) => v + 1)
  }
  useEffect(() => {
    load().catch((err) => warn(err.message))
  }, [])
  return session ? (
    <Studio key={instance} initial={session} library={library} load={load} />
  ) : (
    <main className="splash">
      <img src="/scora.svg" />
      Scora<small>{error || 'Opening studio…'}</small>
      {error && <button onClick={() => location.reload()}>Retry</button>}
    </main>
  )
}

type Dialog =
  'ensemble' | 'print' | 'report' | 'reanalyze' | 'edit' | 'settings' | 'rules' | 'import' | 'sync' | ''
type Menu = 'project' | 'export' | 'source' | 'layers' | ''
function Studio({
  initial,
  library,
  load,
}: {
  initial: Session
  library: Library
  load: (id: string) => Promise<void>
}) {
  const [{ project: p, report: r }, setSession] = useState(initial)
  const ornamentBars = useMemo(() => r.ornaments.flatMap((clues, i) => (clues.length ? [i] : [])), [r])
  const [reviewLow, toggleLow] = useState(false)
  const uncertain = useMemo(
    () =>
      p.bars.flatMap((b, i) =>
        b.parts.some((part) =>
          part.some((n) => n.p !== 'R' && !n.locked && n.confidence != null && n.confidence < 0.65)
        )
          ? [i]
          : []
      ),
    [p]
  )
  const [saved, setSaved] = useState(true)
  const [undo, past] = useState<Project[]>([]),
    [redo, future] = useState<Project[]>([])
  const [menu, menuTo] = useState<Menu>(''),
    [modal, dialog] = useState<Dialog>(() => (window.location.hash === '#ensembles' ? 'ensemble' : ''))
  const [editing, index] = useState(0)
  const [reviewOpen, setReviewOpen] = useState(false)
  const [zoom, magnify] = useState(100),
    [focus, expand] = useState<'chart' | 'score' | ''>('')
  const [split, sideBySide] = useState(localStorage.getItem('scora:split') === 'true')
  const [region, setRegion] = useState<Flag | null>(null)
  const [sidebar, inspect] = useState(true)
  const [overlay, showPitch] = useState(true),
    [visible, showPart] = useState(15)
  const [notice, toast] = useState('')
  const timeout = useRef(0)
  function notify(s: string) {
    toast(s)
    clearTimeout(timeout.current)
    timeout.current = window.setTimeout(() => toast(''), 4400)
  }
  const tr = useTransport(p, r, notify)
  const open = (m: Dialog) => {
    toast('')
    if (m === 'ensemble' && tr.source === 'youtube') tr.change('audio')
    tr.stop()
    menuTo('')
    dialog(m)
  }
  const edit = (i: number, review = false) => {
    setReviewOpen(review)
    index(i)
    open('edit')
  }
  const close = () => dialog('')
  function previous(dir: number) {
    if (reviewLow && uncertain.length) {
      const next =
        dir === 1
          ? (uncertain.find((i) => i > tr.bar) ?? uncertain[0])
          : (uncertain.findLast((i) => i < tr.bar) ?? uncertain.at(-1)!)
      tr.seek(p.starts[next])
      return
    }
    const b = clamp(tr.bar + dir, 0, p.bars.length - 1)
    tr.seek(p.starts[b])
  }
  async function save(next: Project, direction = 0) {
    if (!saved) return false
    tr.stop()
    setSaved(false)
    try {
      const report = await json<Report>('project/' + p.id, send(next, 'PUT'))
      past(direction === -1 ? undo.slice(0, -1) : [...undo.slice(-39), p])
      future(direction === 1 ? redo.slice(0, -1) : direction === -1 ? [...redo, p] : [])
      setRegion(null)
      setSession((s) => ({ ...s, project: next, report }))
      if (next.video !== p.video) tr.change(next.video ? 'youtube' : 'audio')
      if (direction === 0 && modal === 'edit') {
        tr.seek(next.starts[editing])
        notify('Bar ' + (editing + 1) + ' saved · Evaluation updated')
      }
      return true
    } catch (e) {
      notify((e as Error).message)
      return false
    } finally {
      setSaved(true)
    }
  }
  function restore(dir: number) {
    const target = (dir === -1 ? undo : redo).at(-1)
    if (target) void save(target, dir)
  }
  useEffect(() => {
    function keys(e: KeyboardEvent) {
      if (modal === 'ensemble') return
      if (e.key === 'Escape') {
        if (modal) {
          ;(document.querySelector('.modal-title .icon') as HTMLButtonElement)?.click()
        } else if (menu) menuTo('')
        else expand('')
        return
      }
      if (modal || ['INPUT', 'SELECT', 'TEXTAREA'].includes((e.target as HTMLElement)?.tagName)) return
      const key = e.key.toLowerCase()
      if ((e.metaKey || e.ctrlKey) && key === 'z') {
        e.preventDefault()
        restore(e.shiftKey ? 1 : -1)
        return
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return
      if (e.code === 'Space') {
        e.preventDefault()
        tr.toggle()
      }
      if (key === 'arrowleft' || key === 'arrowright') {
        e.preventDefault()
        previous(key === 'arrowleft' ? -1 : 1)
      }
      if (key === 'l') tr.toggleLoop()
      if (key === 'e') edit(tr.bar)
    }
    window.addEventListener('keydown', keys)
    return () => window.removeEventListener('keydown', keys)
  })
  async function download(ext: string, cached?: Blob) {
    menuTo('')
    try {
      const blob =
        cached ??
        (ext === 'txt'
          ? new Blob([r.editorial], { type: 'text/plain;charset=utf-8' })
          : await (await request('export/' + ext, send(p))).blob())
      const native = (window as any).webkit?.messageHandlers?.scoraExport
      if (native) {
        const reader = new FileReader()
        reader.onload = () =>
          native.postMessage({ name: p.title + '.' + ext, payload: String(reader.result).split(',')[1] })
        reader.readAsDataURL(blob)
        return
      }
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = p.title + '.' + ext
      a.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 4000)
    } catch (e) {
      notify((e as Error).message)
    }
  }
  function popup(id: Menu, button: ReactNode, content: ReactNode, cls = '', label = '') {
    return (
      <div className="popup">
        <button
          className={cls}
          aria-label={label || undefined}
          title={label || undefined}
          onClick={() => menuTo(menu === id ? '' : id)}
          aria-expanded={menu === id}
        >
          {button}
        </button>
        {menu === id && (
          <>
            <div className="dismiss" onClick={() => menuTo('')} />
            <div className={'menu ' + id + '-menu'}>{content}</div>
          </>
        )}
      </div>
    )
  }
  const common = { p, close, save }
  function maximize(area: 'score' | 'chart') {
    return (
      <button
        className="icon"
        title={focus ? 'Restore layout' : 'Expand ' + area}
        aria-label={focus ? 'Restore layout' : 'Expand ' + area}
        onClick={() => expand(focus ? '' : area)}
      >
        {focus ? <Minimize /> : <Maximize />}
      </button>
    )
  }
  if (modal === 'ensemble')
    return (
      <Suspense
        fallback={
          <div role="status" className="splash">
            Opening Ensembles…
          </div>
        }
      >
        <StudioLibrary aria={p} exit={close} />
      </Suspense>
    )
  return (
    <div className="studio">
      <audio ref={tr.audio} src={tr.src} preload="auto" />
      <header>
        <div className="logo">
          <img src="/scora.svg" />
          Scora
        </div>
        <i className="divider" />
        {popup(
          'project',
          <>
            <span>{p.title}</span>
            <ChevronDown size={16} />
          </>,
          <>
            <small>Local projects</small>
            {library.items.map((o) => (
              <button
                key={o.id}
                onClick={() => {
                  menuTo('')
                  tr.stop()
                  load(o.id).catch((e) => notify(e.message))
                }}
              >
                {p.id === o.id ? <Check /> : <FileAudio />}
                <span>{p.id === o.id ? p.title : o.title}</span>
                <small>{time(o.duration)}</small>
              </button>
            ))}
            <hr />
            {ornamentBars.length > 0 && (
              <button
                onClick={() => {
                  const n = ornamentBars.find((i) => i > tr.bar) ?? ornamentBars[0]
                  tr.seek(p.starts[n])
                  edit(n)
                  requestAnimationFrame(() =>
                    document.querySelector<HTMLButtonElement>('[aria-label="Ornaments and timing"]')?.click()
                  )
                }}
              >
                <Music2 />
                Next possible ornament<small>{ornamentBars.length} bars</small>
              </button>
            )}
            <button onClick={() => open('reanalyze')}>
              <AudioLines />
              Reanalyze recording
            </button>
            <button onClick={() => open('settings')}>
              <Settings2 />
              Project settings
            </button>
          </>,
          'project-select'
        )}
        <span className="saved" title={saved ? 'Saved locally' : 'Saving'}>
          {saved ? <CloudCheck /> : <LoaderCircle className="spin" />}
          <span>{saved ? 'Saved locally' : 'Saving…'}</span>
        </span>
        <div className="header-actions">
          <button
            className="outlined"
            disabled={!saved}
            onClick={() => open('ensemble')}
            title="Ensemble studio"
          >
            <Music4 /> Ensembles
          </button>
          <button className="outlined" onClick={() => open('import')}>
            <Upload />
            Import audio
          </button>
          {popup(
            'export',
            <>
              <Download />
              Export
              <ChevronDown size={14} />
            </>,
            <>
              <button onClick={() => download('mid')}>
                <FileAudio />
                MIDI<small>.mid</small>
              </button>
              <button onClick={() => download('musicxml')}>
                <FileMusic />
                MusicXML<small>.musicxml</small>
              </button>
              <button onClick={() => download('ly')}>
                <FileCode2 />
                LilyPond<small>.ly</small>
              </button>
              <hr />
              <button aria-label="Page layout and PDF" onClick={() => open('print')}>
                <Settings2 />
                Page layout &amp; PDF
              </button>
            </>,
            'primary'
          )}
          <i className="divider" />
          <button
            className="icon"
            title="Project settings"
            aria-label="Project settings"
            onClick={() => open('settings')}
          >
            <Settings />
          </button>
        </div>
      </header>
      <div className="transport">
        <div className="play-controls">
          <button
            className="icon"
            title="Previous bar (←)"
            aria-label="Previous bar"
            onClick={() => previous(-1)}
          >
            <SkipBack fill="currentColor" />
          </button>
          <button
            className="play"
            title={tr.playing ? 'Pause (Space)' : 'Play (Space)'}
            aria-label={tr.playing ? 'Pause' : 'Play'}
            onClick={tr.toggle}
          >
            {tr.playing ? <Pause fill="currentColor" /> : <Play fill="currentColor" />}
          </button>
          <button className="icon" title="Next bar (→)" aria-label="Next bar" onClick={() => previous(1)}>
            <SkipForward fill="currentColor" />
          </button>
          <button
            className={'icon loop ' + (tr.loop ? 'on' : '')}
            aria-pressed={tr.loop}
            aria-label="Loop bar"
            title="Loop selected bar (L)"
            onClick={tr.toggleLoop}
          >
            <Repeat />
          </button>
        </div>
        <i className="divider" />
        <div className="counter">
          {time(tr.time)}
          <small>/ {time(tr.total)}</small>
        </div>
        <Waveform tr={tr} peaks={initial.peaks} />
        <button className="song-details" title="Tempo and tonality settings" onClick={() => open('settings')}>
          <span>
            <Music2 size={16} fill="currentColor" />
            {p.bpm} <small>BPM</small>
          </span>
          <i className="divider" />
          <span>{p.meter}</span>
          <i className="divider" />
          <span>{p.key}</span>
        </button>
        <i className="divider" />
        <div className="volume">
          <button
            className="icon"
            title="Mute playback"
            aria-label="Mute playback"
            onClick={() => tr.setVolume(tr.volume ? 0 : 0.7)}
          >
            {tr.volume > 0.5 ? <Volume2 /> : tr.volume ? <Volume1 /> : <VolumeX />}
          </button>
          <input
            aria-label="Volume"
            type="range"
            min="0"
            max="1"
            step=".01"
            value={tr.volume}
            onChange={(e) => tr.setVolume(+e.target.value)}
            style={{
              background:
                'linear-gradient(to right,var(--accent) ' +
                tr.volume * 100 +
                '%, #42444d ' +
                tr.volume * 100 +
                '%)',
            }}
          />
        </div>
      </div>
      <main className={sidebar ? '' : 'no-side'}>
        <div className={'workspace ' + (focus ? 'single' : split ? 'split' : '')}>
          {focus !== 'score' && (
            <section className="spectrum">
              <div className="toolbar">
                <div className="panel-title">
                  <AudioLines className="colored" />
                  <h2>Spectrogram</h2>
                </div>
                <i className="divider" />
                {popup(
                  'source',
                  <>
                    {sourceNames[tr.source]}
                    <ChevronDown size={14} />
                  </>,
                  <>
                    {(Object.keys(sourceNames) as Source[])
                      .filter((k) => !['violin1', 'violin2'].includes(k) || p.strings)
                      .filter((k) => !['voice', 'ensemble'].includes(k) || p.stems)
                      .map((k) => (
                        <button
                          key={k}
                          onClick={() => {
                            menuTo('')
                            if (k === 'youtube' && !p.video) open('sync')
                            else tr.change(k)
                          }}
                          className={tr.source === k ? 'chosen' : ''}
                        >
                          {sourceNames[k]}
                          {tr.source === k && <Check />}
                        </button>
                      ))}
                    {p.video && (
                      <button onClick={() => open('sync')}>
                        <Link2 />
                        Edit video link
                      </button>
                    )}
                  </>,
                  'source'
                )}
                <button
                  className="pitch-toggle end"
                  aria-label="Pitch overlay"
                  aria-pressed={overlay}
                  onClick={() => showPitch(!overlay)}
                >
                  <span>Pitch overlay</span>
                  <i />
                </button>
                {popup(
                  'layers',
                  <Settings2 />,
                  <>
                    <small>Pitch layers</small>
                    {names.map((name, i) => (
                      <button
                        key={i}
                        onClick={() => {
                          showPitch(true)
                          showPart(visible ^ (1 << i))
                        }}
                      >
                        <b style={{ background: colors[i] }} />
                        {name}
                        {(visible & (1 << i)) !== 0 && <Check />}
                      </button>
                    ))}
                  </>,
                  'icon',
                  'Pitch layers'
                )}
                <i className="divider" />
                {maximize('chart')}
              </div>
              <Chart
                region={sidebar ? region : null}
                p={p}
                tr={tr}
                overlay={overlay}
                visible={visible}
                zoom={zoom / 100}
              />
            </section>
          )}
          {focus !== 'chart' && (
            <section className="notation">
              <div className="toolbar">
                <div className="panel-title">
                  <Music4 className="colored" />
                  <h2>Score</h2>
                </div>
                <i className="divider" />
                <div className="bar-select">
                  <button className="icon" onClick={() => previous(-1)} title="Previous">
                    <ChevronLeft />
                  </button>
                  <label>
                    Bar{' '}
                    <input
                      aria-label="Bar number"
                      key={tr.bar}
                      defaultValue={tr.bar + 1}
                      type="text"
                      inputMode="numeric"
                      onFocus={(e) => e.target.select()}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') e.currentTarget.blur()
                      }}
                      onBlur={(e) => {
                        const n = parseInt(e.target.value)
                        if (n >= 1 && n <= p.bars.length && n !== tr.bar + 1) tr.seek(p.starts[n - 1])
                        else e.target.value = String(tr.bar + 1)
                      }}
                      style={{ width: Math.max(1.1, String(tr.bar + 1).length * 0.75) + 'em' }}
                    />
                    <small>/ {p.bars.length}</small>
                  </label>
                  <button className="icon" onClick={() => previous(1)} title="Next">
                    <ChevronRight />
                  </button>
                </div>
                <button
                  className="edit-bar ultra-button end"
                  aria-label="GPT review"
                  onClick={() => edit(tr.bar, true)}
                  title="Review the selected bar with GPT-6.3 Astra · Ultra"
                >
                  <Sparkles />
                  <span>GPT review</span>
                </button>
                <button
                  className="edit-bar"
                  aria-label="Edit bar"
                  onClick={() => edit(tr.bar)}
                  title="Edit selected bar (E)"
                >
                  <PencilLine />
                  <span>Edit bar</span>
                </button>
                <div className="undo-controls">
                  <button
                    className="icon"
                    disabled={!undo.length || !saved}
                    onClick={() => restore(-1)}
                    aria-label="Undo"
                    title="Undo (⌘ Z)"
                  >
                    <Undo2 />
                  </button>
                  <button
                    className="icon"
                    disabled={!redo.length || !saved}
                    onClick={() => restore(1)}
                    aria-label="Redo"
                    title="Redo (⇧ ⌘ Z)"
                  >
                    <Redo2 />
                  </button>
                </div>
                <i className="divider" />
                <div className="zoom">
                  <button
                    className="icon"
                    title="Zoom out"
                    aria-label="Zoom out"
                    disabled={zoom <= 70}
                    onClick={() => magnify(zoom - 10)}
                  >
                    <Minus />
                  </button>
                  <button onClick={() => magnify(100)} title="Reset zoom">
                    {zoom}%
                  </button>
                  <button
                    className="icon"
                    title="Zoom in"
                    aria-label="Zoom in"
                    disabled={zoom >= 180}
                    onClick={() => magnify(zoom + 10)}
                  >
                    <Plus />
                  </button>
                </div>
                <i className="divider" />
                {maximize('score')}
              </div>
              <Score lowConfidence={reviewLow} p={p} r={r} tr={tr} zoom={zoom / 100} edit={edit} />
            </section>
          )}
        </div>
        {sidebar && (
          <Inspector
            load={load}
            download={download}
            save={save}
            showReport={() => open('report')}
            region={(f) => {
              if (f && focus === 'score') expand('')
              setRegion(f)
            }}
            p={p}
            r={r}
            tr={tr}
            edit={edit}
            showRules={() => open('rules')}
          />
        )}
      </main>
      <footer>
        <span className="status">
          <b />
          {p.id === 'study' ? 'Study project' : p.model}
        </span>
        <i className="divider" />
        <span>A4 = {p.tuning} Hz</span>
        <i className="divider" />
        <button onClick={() => open('sync')}>
          <Link2 />
          {p.video ? 'YouTube linked' : 'Sync YouTube'}
        </button>
        {(uncertain.length > 0 || reviewLow) && (
          <button
            aria-label="Review low-confidence notes"
            title="Show notes below 65%. Arrow keys step through affected bars."
            aria-pressed={reviewLow}
            onClick={() => {
              if (!reviewLow) tr.seek(p.starts[uncertain.find((i) => i >= tr.bar) ?? uncertain[0]])
              toggleLow(!reviewLow)
            }}
            className="low-mode"
          >
            {reviewLow ? 'Reviewing' : 'Review'} low confidence · {uncertain.length} bars
          </button>
        )}
        <button className="end" title="Keyboard shortcuts" onClick={() => open('settings')}>
          <Keyboard />
          Shortcuts
        </button>
        <i className="divider" />
        <button
          className="layout-btn"
          title={split ? 'Stacked layout' : 'Side-by-side layout'}
          aria-label={split ? 'Stacked layout' : 'Side-by-side layout'}
          onClick={() => {
            localStorage.setItem('scora:split', String(!split))
            sideBySide(!split)
            expand('')
          }}
        >
          {split ? <Rows2 /> : <Columns2 />}
        </button>
        <button
          className={'layout-btn ' + (sidebar ? 'active' : '')}
          title="Toggle evaluation panel"
          aria-label="Toggle evaluation panel"
          onClick={() => inspect(!sidebar)}
        >
          <PanelRight />
        </button>
      </footer>
      {tr.source === 'youtube' && (
        <div className="youtube">
          <div>
            <button onClick={() => open('sync')}>
              <Link2 />
              {tr.ready ? 'YouTube sync' : 'Connecting to YouTube…'}
            </button>
            <button aria-label="Close video" className="icon" onClick={() => tr.change('audio')}>
              <X />
            </button>
          </div>
          <div className="video">
            <div id="yt-host" />
          </div>
        </div>
      )}
      {modal === 'reanalyze' && <LocalPass {...common} />}
      {modal === 'edit' && <Edit {...common} r={r} index={editing} reviewOpen={reviewOpen} />}
      {modal === 'settings' && <ProjectSettings {...common} />}
      {modal === 'print' && <Print {...common} download={download} />}
      {modal === 'report' && (
        <Modal wide title="Editorial report" close={close}>
          <div className="modal-body">
            <pre className="report-text">{r.editorial}</pre>
          </div>
          <div className="actions">
            <button onClick={close}>Done</button>
            <button className="primary" onClick={() => download('txt')}>
              <Download />
              Save report
            </button>
          </div>
        </Modal>
      )}
      {modal === 'rules' && <Rules r={r} close={close} />}
      {(modal === 'import' || modal === 'sync') && (
        <Import
          useAudio={() => tr.change('audio')}
          {...common}
          split={library.split}
          load={load}
          tab={modal === 'sync'}
        />
      )}
      {notice && (
        <button className="toast" onClick={() => toast('')}>
          {notice}
          <X size={14} />
        </button>
      )}
    </div>
  )
}
createRoot(document.getElementById('root')!).render(<App />)
