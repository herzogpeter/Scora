import { useEffect, useState } from 'react'
import { ChevronDown, ChevronRight, Piano, RotateCcw } from 'lucide-react'
import { beat, displayPitch, json, midi, send, ticks, type Bar, type Project } from './model'
import './continuo.css'

type Style = Project['continuo_style']
type Chord = [tick: number, length: number, pitches: string[]]
type Props = {
  p: Project
  index: number
  draft: () => Project | undefined
  revision: number
  change: (b: Bar, style: Style, print: boolean) => void
}
const textures: Record<Style, string> = {
  simple: 'Play where figures are written. Unfigured bass stays unaccompanied.',
  full: 'Reinforce consonant triads with octaves and play the chord together.',
  sparse: 'Keep written intervals. Omit implied fifths and add a third over plain bass.',
  french: 'Keep common tones in compact chords with a light upward roll.',
  italian: 'Spread the chord more widely and sound its notes in succession.',
}

export function Continuo({ p, index, draft, revision, change }: Props) {
  const [expanded, expand] = useState(false)
  const { continuo_style: style, print_keyboard: print } = p
  const [keyboard, setKeyboard] = useState(p.bars[index].keyboard)
  const [chords, setChords] = useState<Chord[]>([])
  const [tick, choose] = useState(0)
  const [text, write] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, warn] = useState('')

  // The editor produces a fresh draft function on every render. Fetch only when
  // its musical content changes and discard stale responses during rapid edits.
  useEffect(() => {
    if (!expanded) return
    const project = draft()
    if (!project) {
      setChords([])
      setBusy(false)
      warn('Finish the score edits to update the keyboard preview.')
      return
    }
    setKeyboard(project.bars[index].keyboard)
    setBusy(true)
    warn('')
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      try {
        const result = await json<Chord[]>('continuo/' + index, {
          ...send(project),
          signal: controller.signal,
        })
        if (!controller.signal.aborted) setChords(result)
      } catch (err) {
        if (!controller.signal.aborted) {
          setChords([])
          warn((err as Error).message)
        }
      } finally {
        if (!controller.signal.aborted) setBusy(false)
      }
    }, 90)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [expanded, index, revision])

  const active = chords.find(([start, length]) => start <= tick && start + length > tick)
  const shown = keyboard[tick] ?? active?.[2] ?? []
  function select(t: number) {
    choose(t)
    write(null)
    warn('')
  }
  function update(nextStyle: Style, nextPrint: boolean, override?: string[] | null) {
    const project = draft()
    if (!project) return
    const bar = project.bars[index]
    const chords = { ...bar.keyboard }
    if (override !== undefined) {
      if (override === null) delete chords[tick]
      else chords[tick] = override
      write(null)
    }
    change({ ...bar, keyboard: chords }, nextStyle, nextPrint)
  }
  function setChord() {
    const notes = (text ?? shown.join(' '))
      .trim()
      .split(/[\s,]+/)
      .map((x) =>
        x
          .replace(/^./, (x) => x.toUpperCase())
          .replace('♭', 'b')
          .replace('♯', '#')
      )
    if (
      notes.length > 6 ||
      notes.some((n) => !/^[A-G][b#]?[1-7]$/.test(n)) ||
      new Set(notes.map(midi)).size !== notes.length
    ) {
      warn('Enter one to six distinct pitches, such as D4 F4 A4. Use Silence for a rest.')
      return
    }
    update(style, print, notes)
  }

  return (
    <section className="continuo-box">
      <button
        type="button"
        className="continuo-heading"
        aria-label="Continuo realization"
        aria-expanded={expanded}
        onClick={() => expand(!expanded)}
      >
        <Piano size={15} /> Continuo realization <small>{style}</small>
        {expanded ? <ChevronDown className="end" size={16} /> : <ChevronRight className="end" size={16} />}
      </button>
      {expanded && (
        <div className="continuo-body">
          <div className="continuo-controls">
            <label>
              Project style
              <select
                aria-label="Continuo style"
                value={style}
                onChange={(e) => update(e.target.value as Style, print)}
              >
                {Object.keys(textures).map((s) => (
                  <option key={s} value={s}>
                    {s[0].toUpperCase() + s.slice(1)}
                  </option>
                ))}
              </select>
            </label>
            <p>{textures[style]} Changes apply to the whole score.</p>
          </div>
          <div className="continuo-timeline" aria-busy={busy} aria-label="Keyboard realization">
            {chords.map(([t, d, notes]) => (
              <button
                type="button"
                key={t}
                onClick={() => select(t)}
                style={{ flexGrow: d }}
                aria-label={'Keyboard at beat ' + beat(t, p)}
                aria-pressed={active?.[0] === t}
                title={d + ' sixteenths · ' + (keyboard[t] ? 'Edited' : 'Generated')}
              >
                <small>Beat {beat(t, p)}</small>
                <span>
                  {notes.length
                    ? [...notes]
                        .sort((a, b) => midi(b) - midi(a))
                        .map(displayPitch)
                        .join('\n')
                    : '—'}
                </span>
                <small>{keyboard[t] ? 'Edited' : 'Auto'}</small>
              </button>
            ))}
            {!chords.length && (
              <small>{busy ? 'Realizing…' : 'No keyboard notes here. Choose a beat to add a chord.'}</small>
            )}
          </div>
          <div className="continuo-controls">
            <label>
              Onset
              <select aria-label="Keyboard beat" value={tick} onChange={(e) => select(+e.target.value)}>
                {Array.from({ length: ticks(p) }, (_, i) => (
                  <option key={i} value={i}>
                    Beat {beat(i, p)}
                  </option>
                ))}
              </select>
            </label>
            <label className="continuo-pitches">
              Keyboard pitches
              <input
                value={text ?? shown.join(' ')}
                placeholder="D4 F4 A4"
                onChange={(e) => {
                  write(e.target.value)
                  warn('')
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !busy) {
                    e.preventDefault()
                    setChord()
                  }
                }}
              />
            </label>
            <button type="button" className="outlined" disabled={busy} onClick={setChord}>
              Set chord
            </button>
            <button
              type="button"
              className="outlined"
              disabled={busy}
              onClick={() => update(style, print, [])}
            >
              Silence
            </button>
            <button
              type="button"
              className="outlined"
              disabled={busy || !keyboard[tick]}
              onClick={() => update(style, print, null)}
            >
              <RotateCcw size={14} /> Reset
            </button>
          </div>
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          <p>
            {text !== null
              ? 'Press Enter or Set chord to stage your pitches.'
              : 'Choose any beat to insert a chord. Reset restores the generated part.'}{' '}
            These edits leave the figures and bass intact.
          </p>
          {style === 'simple' &&
          !p.bars.some((b, i) => Object.keys(i === index ? keyboard : b.keyboard).length > 0) ? (
            <label className="check">
              <input type="checkbox" checked={print} onChange={(e) => update(style, e.target.checked)} />
              Include keyboard staff in engraved exports
            </label>
          ) : (
            <small>The keyboard part is included in exports.</small>
          )}
        </div>
      )}
    </section>
  )
}
