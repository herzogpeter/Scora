import { useRef, useState, type ReactNode } from 'react'
import { FileUp, Play, Plus, X } from 'lucide-react'
import type { Comparison } from './Accuracy'
import { json, media, names, send, type Project } from './model'

type Edition = {
  parts: { id: string; name: string }[]
  mapping: string[]
  measures: number
}
type Alignment = {
  project: Project
  differences: { bar: number; agreement: number; seconds: number }[]
}
type Props = {
  p: Project
  time: number
  load: (id: string) => Promise<void>
  children: (data: Comparison) => ReactNode
}
type Anchor = { bar: string; seconds: string }

function performanceOrder(s: string, measures: number) {
  if (!s.trim()) return undefined
  const bars: number[] = []
  for (const span of s.split(',')) {
    const match = span.trim().match(/^(\d+)(?:\s*[-–]\s*(\d+))?$/)
    if (!match) throw Error('Enter bar numbers or ranges separated by commas.')
    const start = Number(match[1]),
      end = Number(match[2] ?? match[1])
    if (start < 1 || start > end || end > measures)
      throw Error('Use ascending ranges within bars 1–' + measures + '.')
    if (bars.length + end - start + 1 > 4000) throw Error('Limit the performed order to 4,000 bars.')
    for (let i = start; i <= end; i++) bars.push(i)
  }
  return bars
}

function anchorsFor(rows: Anchor[], duration: number) {
  const result: Record<number, number> = {}
  for (const row of rows) {
    const bar = Number(row.bar),
      sec = Number(row.seconds)
    if (
      !Number.isInteger(bar) ||
      bar < 1 ||
      !row.seconds.trim() ||
      !Number.isFinite(sec) ||
      sec < 0 ||
      sec > duration
    )
      throw Error('Every anchor needs a positive bar number and a time within the recording.')
    if (bar in result) throw Error('Use each anchor bar once.')
    result[bar] = sec
  }
  const sorted = Object.values(result)
  if (sorted.some((s, i) => i > 0 && sorted[i - 1] >= s))
    throw Error('Anchor times must increase with bar number.')
  return result
}

export function ReferenceEdition({ p, time, load, children }: Props) {
  const picker = useRef<HTMLInputElement>(null)
  const player = useRef<HTMLAudioElement>(null)
  const [file, setFile] = useState<File>()
  const [edition, setEdition] = useState<Edition>()
  const [order, setOrder] = useState('')
  const [transpose, setTranspose] = useState('0')
  const [anchors, setAnchors] = useState<Anchor[]>([])
  const [busy, setBusy] = useState('')
  const [error, warn] = useState('')
  const [aligned, setAligned] = useState<Alignment>()
  const [comparison, setComparison] = useState<Comparison>()
  const [saved, setSaved] = useState('')
  const [limit, show] = useState(8)
  function invalidate() {
    setAligned(undefined)
    setComparison(undefined)
    setSaved('')
    warn('')
    show(8)
  }
  function reset() {
    invalidate()
    setFile(undefined)
    setEdition(undefined)
    setAnchors([])
    setTranspose('0')
    setOrder('')
  }
  async function task(reason: string, work: () => Promise<void>) {
    if (busy) return
    warn('')
    setBusy(reason)
    try {
      await work()
    } catch (e) {
      warn((e as Error).message)
    } finally {
      setBusy('')
    }
  }
  function inspect(next: File) {
    reset()
    void task('Reading the edition…', async () => {
      const body = new FormData()
      body.set('file', next)
      const meta = await json<Edition>('reference/inspect', { method: 'POST', body })
      setEdition(meta)
      setFile(next)
    })
  }
  function read(align: boolean) {
    if (!file || !edition) return
    invalidate()
    void task(align ? 'Aligning edition to audio…' : 'Comparing written parts…', async () => {
      const shift = Number(transpose)
      if (!transpose.trim() || !Number.isInteger(shift) || Math.abs(shift) > 24)
        throw Error('Transpose by a whole number of semitones from −24 to 24.')
      const mapping = edition.mapping
      const active = mapping.filter(Boolean)
      if (!active.length || new Set(active).size !== active.length)
        throw Error('Choose at least one part and use each part on only one staff.')
      const options = {
        mapping,
        order: performanceOrder(order, edition.measures),
        transpose: shift,
        tuning: p.tuning,
        bpm: p.bpm,
      }
      const points = align ? anchorsFor(anchors, p.duration) : {}
      const body = new FormData()
      body.set('file', file)
      body.set('options', JSON.stringify(options))
      const reference = await json<Project>('reference/read', { method: 'POST', body })
      if (align) {
        if (Object.keys(points).some((key) => +key > reference.bars.length + 1))
          throw Error('Anchor bars must be between 1 and ' + (reference.bars.length + 1) + '.')
        setAligned(await json<Alignment>('reference/align', send({ project: p, reference, anchors: points })))
      } else setComparison(await json<Comparison>('accuracy', send({ project: p, reference })))
    })
  }
  function anchorEdit(next: Anchor[]) {
    invalidate()
    setAnchors(next)
  }
  function copy() {
    if (!aligned) return
    void task('Opening a new local project…', async () => {
      let id = saved
      if (!id) {
        id = (await json<{ id: string }>('reference/copy', send({ project: p, reference: aligned.project })))
          .id
        setSaved(id)
      }
      await load(id)
    })
  }
  async function listen(seconds: number) {
    const audio = player.current
    if (!audio) return
    audio.currentTime = seconds
    try {
      await audio.play()
    } catch {
      warn('The local recording could not be played.')
    }
  }
  return (
    <>
      <section>
        <h3>Reference-assisted score</h3>
        <p>
          Compare a local MusicXML edition or align it to this recording. An edition can differ from the
          performance. Agreement here is separate from verified accuracy.
        </p>
        <fieldset className="edition-fields" disabled={!!busy}>
          <div className="accuracy-controls">
            <input
              ref={picker}
              type="file"
              aria-label="MusicXML file"
              hidden
              accept=".xml,.musicxml,.mxl"
              onChange={(e) => {
                const next = e.currentTarget.files?.[0]
                if (next) inspect(next)
                e.currentTarget.value = ''
              }}
            />
            <button className="outlined" onClick={() => picker.current?.click()}>
              <FileUp />
              {file ? 'Replace edition' : 'Choose MusicXML'}
            </button>
            {file && edition && (
              <>
                <span title={file.name}>
                  {file.name} · {edition.measures} bars
                </span>
                <button aria-label="Remove edition" className="icon" onClick={reset}>
                  <X />
                </button>
              </>
            )}
          </div>
          {edition && (
            <>
              <div className="edition-grid">
                {edition.mapping.map((value, v) => (
                  <label key={v}>
                    {names[v]}
                    <select
                      aria-label={'Map ' + names[v]}
                      value={value}
                      onChange={(e) => {
                        invalidate()
                        const mapping = edition.mapping.slice()
                        mapping[v] = e.target.value
                        setEdition({ ...edition, mapping })
                      }}
                    >
                      <option value="">Rest</option>
                      {edition.parts.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.name || a.id} · {a.id}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
                <label>
                  Performed order{' '}
                  <input
                    value={order}
                    placeholder="Written repeats, or 1–8, 1–4, 10"
                    onChange={(e) => {
                      invalidate()
                      setOrder(e.target.value)
                    }}
                  />
                </label>
                <label>
                  Transpose (semitones){' '}
                  <input
                    type="number"
                    min="-24"
                    max="24"
                    step="1"
                    value={transpose}
                    onChange={(e) => {
                      invalidate()
                      setTranspose(e.target.value)
                    }}
                  />
                </label>
              </div>
              <p>
                Number bars from 1 in file order. List ranges to specify cuts or repeats. Leave blank to use
                the edition’s repeat marks.
              </p>
              <details>
                <summary>Bar anchors · {anchors.length}</summary>
                <p>
                  Pair a performed bar with its start in seconds. Use the next bar after the final one for the
                  end time. Without anchors, Scora estimates the alignment.
                </p>
                {anchors.map((a, i) => (
                  <div key={i} className="accuracy-controls">
                    <label>
                      Performed bar{' '}
                      <input
                        type="number"
                        min={1}
                        value={a.bar}
                        onChange={(e) =>
                          anchorEdit(anchors.map((v, j) => (j === i ? { ...v, bar: e.target.value } : v)))
                        }
                      />
                    </label>
                    <label>
                      Start in seconds{' '}
                      <input
                        type="number"
                        min={0}
                        max={p.duration}
                        step="0.001"
                        value={a.seconds}
                        onChange={(e) =>
                          anchorEdit(anchors.map((v, j) => (j === i ? { ...v, seconds: e.target.value } : v)))
                        }
                      />
                    </label>
                    <button
                      className="icon"
                      aria-label={'Remove anchor ' + (i + 1)}
                      onClick={() => anchorEdit(anchors.filter((_, j) => j !== i))}
                    >
                      <X />
                    </button>
                  </div>
                ))}
                <button
                  className="editorial-action"
                  onClick={() =>
                    anchorEdit([
                      ...anchors,
                      { bar: '', seconds: (player.current?.currentTime || time).toFixed(3) },
                    ])
                  }
                >
                  <Plus size={15} />
                  Add anchor
                </button>
              </details>
              <audio
                aria-label="Edition alignment recording"
                controls
                preload="metadata"
                src={media(p, 'audio.wav')}
                ref={player}
              />
              <div className="accuracy-controls">
                <button className="outlined" onClick={() => read(false)}>
                  Compare edition
                </button>
                <button className="primary" onClick={() => read(true)}>
                  Align to recording
                </button>
              </div>
            </>
          )}
        </fieldset>
        {busy && <p role="status">{busy}</p>}
        {error && (
          <p role="alert" className="accuracy-error">
            {error}
          </p>
        )}
      </section>
      {comparison && children(comparison)}
      {aligned && (
        <section aria-label="Alignment preview">
          <h3>Aligned edition · {aligned.project.bars.length} bars</h3>
          <p>
            The lowest pitch agreement with the current draft appears first. Listen at each proposed boundary.
            Saving opens a new project and preserves your current draft.
          </p>
          <div className="accuracy-controls">
            <button disabled={!!busy} className="primary" onClick={copy}>
              {saved ? 'Open saved copy' : 'Save aligned copy'}
            </button>
          </div>
          {aligned.differences.slice(0, limit).map((row) => (
            <button key={row.bar} className="accuracy-diff" onClick={() => listen(row.seconds)}>
              <span>Bar {row.bar}</span>
              <span>{row.seconds.toFixed(3)} s</span>
              <span>{Math.round(100 * row.agreement)}% agreement</span>
              <Play size={13} />
            </button>
          ))}
          {aligned.differences.length > limit && (
            <button className="editorial-action" onClick={() => show(limit + 20)}>
              Show more bars
            </button>
          )}
        </section>
      )}
    </>
  )
}
