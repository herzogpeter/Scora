import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowUpRight, Layers3, Music4, Plus, Upload } from 'lucide-react'
import { json, send, type Project } from './model'
import { Ensemble } from './Ensemble'
import { EnsembleReview } from './EnsembleReview'
import type { EnsembleScore, Profile } from './ensembleTypes'
import './studioLibrary.css'
import { EnsembleImport } from './EnsembleImport'
import { EnsembleAudio } from './EnsembleAudio'
import { EnsemblePlayer } from './EnsemblePlayer'
type Entry = { id: string; title: string; bars: number; tracks: number; profile: string }

export function StudioLibrary({ aria, exit }: { aria: Project; exit: () => void }) {
  const [items, setItems] = useState<Entry[]>([])
  const [score, show] = useState<EnsembleScore>()
  const [problem, warn] = useState('')
  const [busy, setBusy] = useState(false)
  const [title, setTitle] = useState('Untitled ensemble')
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [selected, choose] = useState('general')
  const profile = profiles.find((p) => p.id === selected)
  useEffect(() => {
    json<Profile[]>('ensemble/profiles')
      .then(setProfiles)
      .catch((e) => warn(e.message))
  }, [])
  const [count, setCount] = useState(8)
  useEffect(() => {
    if (!score)
      json<Entry[]>('ensemble/scores')
        .then(setItems)
        .catch((e) => warn(e.message))
  }, [score])
  async function launch(fn: () => Promise<EnsembleScore | undefined>) {
    if (busy) return
    warn('')
    setBusy(true)
    try {
      show(await fn())
    } catch (e) {
      warn((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const save = (p: EnsembleScore) => json<EnsembleScore>('ensemble/scores/' + p.id, send(p, 'PUT'))
  if (score)
    return (
      <Ensemble
        key={score.id}
        initial={score}
        onSave={save}
        toolbar={(ctx) => <EnsemblePlayer ctx={ctx} />}
        belowToolbar={(ctx) => (ctx.score.audio ? <EnsembleAudio ctx={ctx} /> : null)}
        review={(ctx) => <EnsembleReview ctx={ctx} />}
        onExit={() => {
          setItems([])
          show(undefined)
        }}
      />
    )
  return (
    <main className="studio-library">
      <div className="lib-body">
        <button className="lib-back" onClick={exit} disabled={busy}>
          <ArrowLeft />
          Baroque studio
        </button>
        <h1>Ensembles</h1>
        <p>Work with independent voices, chords and instruments. Your projects stay on this computer.</p>
        <EnsembleImport profiles={profiles} busy={busy} launch={launch} />
        {problem && <p role="alert">{problem}</p>}
        <section>
          <div className="lib-head">
            <Layers3 />
            New score
          </div>
          <fieldset disabled={busy || !profile}>
            <div className="lib-form">
              <label>
                Musical profile
                <select value={selected} onChange={(e) => choose(e.target.value)}>
                  {profiles.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <p style={{ flex: 2 }}>
                {profile?.description}
                <br />
                {profile?.tracks.map((t) => t.name).join('  ·  ')}
              </p>
            </div>
            <div className="lib-form">
              <label>
                Score title
                <input value={title} maxLength={140} onChange={(e) => setTitle(e.target.value)} />
              </label>
              <label>
                Bars
                <input
                  type="number"
                  min={1}
                  max={4000}
                  value={count || ''}
                  onChange={(e) => setCount(Number(e.target.value))}
                />
              </label>
              <button
                className="primary"
                disabled={!title.trim() || !Number.isInteger(count) || count < 1 || count > 4000}
                onClick={() =>
                  launch(() =>
                    json(
                      'ensemble/scores',
                      send({
                        title,
                        profile: selected,
                        tracks: profile?.tracks,
                        bars: Array.from({ length: count }, (_, i) => ({ start: i * 2, end: (i + 1) * 2 })),
                      })
                    )
                  )
                }
              >
                <Plus />
                Create score
              </button>
            </div>
            <div className="lib-tools">
              <button
                className="outlined"
                onClick={() => launch(() => json('ensemble/copy/' + aria.id, { method: 'POST' }))}
              >
                <Music4 />
                Copy current aria
              </button>
              <label className="outlined lib-file">
                <Upload />
                Open score JSON
                <input
                  type="file"
                  accept=".json"
                  aria-label="Open score JSON"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) void launch(async () => json('ensemble/scores', send(JSON.parse(await f.text()))))
                    e.target.value = ''
                  }}
                />
              </label>
            </div>
            <p>
              Copy the four written parts and recording of <em>{aria.title}</em>. Figured bass, slurs and
              historical review stay in the original. JSON opens as a new score without audio.
            </p>
          </fieldset>
        </section>
        <section>
          <div className="lib-head">
            Local scores <span>{items.length}</span>
          </div>
          {items.length === 0 && <p>Create or import your first score above.</p>}
          {items.map((it) => (
            <button
              key={it.id}
              className="lib-row"
              disabled={busy}
              onClick={() => launch(() => json('ensemble/scores/' + it.id))}
            >
              <Music4 />
              <b>{it.title}</b>
              <span>
                {it.profile} · {it.tracks} tracks · {it.bars} bars
              </span>
              <ArrowUpRight />
            </button>
          ))}
        </section>
      </div>
    </main>
  )
}
