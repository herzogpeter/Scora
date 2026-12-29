import { useEffect, useState, type FormEvent } from 'react'
import { AudioLines, FileAudio } from 'lucide-react'
import type { Profile, EnsembleScore } from './ensembleTypes'
import { json, keys } from './model'
import './ensembleAudio.css'

type Decoders = { profiles: string[]; demucs: boolean; split: string[] }
type Progress = { percent: number; message: string; error?: string; score?: EnsembleScore }
type Props = {
  profiles: Profile[]
  busy: boolean
  launch: (fn: () => Promise<EnsembleScore>) => Promise<void>
}
export function EnsembleImport({ profiles, busy, launch }: Props) {
  const [decoders, load] = useState<Decoders>()
  const [error, fail] = useState('')
  const [progress, report] = useState<Progress>()
  const [file, choose] = useState<File>()
  const [title, name] = useState('')
  const [chosen, select] = useState('')
  const [separate, split] = useState(false)
  useEffect(() => {
    json<Decoders>('ensemble/decoders')
      .then(load)
      .catch((e) => fail(e.message))
  }, [])
  const available = profiles.filter((p) => decoders?.profiles.includes(p.id))
  const profile = available.find((p) => p.id === chosen) ?? available[0]
  const canSplit = Boolean(profile && decoders?.split.includes(profile.id))
  function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!profile || !file || busy) return
    const form = new FormData(e.currentTarget)
    form.set('file', file)
    form.set('profile', profile.id)
    form.set('title', title.trim() || 'Untitled recording')
    form.set('split', String(!!(separate && canSplit && decoders?.demucs)))
    form.set('align', String(form.has('align')))
    if (!form.get('bpm')) form.set('bpm', '0')
    void launch(async () => {
      if (file.size > 1024 ** 3) throw Error('Choose a recording up to 1 GiB.')
      report({ percent: 0, message: 'Opening recording…' })
      try {
        const { id } = await json<{ id: string }>('ensemble/import', { method: 'POST', body: form })
        while (true) {
          const task = await json<Progress>('ensemble/jobs/' + id, { cache: 'no-store' })
          if (task.error) throw Error(task.error)
          if (task.score) return task.score
          report(task)
          await new Promise((resolve) => setTimeout(resolve, 550))
        }
      } finally {
        report(undefined)
      }
    })
  }
  return (
    <section>
      <div className="lib-head">
        <AudioLines />
        Transcribe recording<span>0.25 s – 30 min · Up to 1 GiB</span>
      </div>
      {error ? (
        <p role="alert">{error}</p>
      ) : (
        <form onSubmit={send}>
          <fieldset disabled={busy || !profile}>
            <div className="lib-form">
              <label>
                Recording profile
                <select value={profile?.id ?? ''} onChange={(e) => select(e.target.value)}>
                  {available.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="outlined lib-file ens-recording">
                <FileAudio />
                {file ? 'Replace audio' : 'Choose audio'}
                <input
                  aria-label="Choose ensemble recording"
                  type="file"
                  accept="audio/*,video/*,.aif,.aiff,.flac,.ogg,.m4a"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) {
                      choose(f)
                      name(f.name.replace(/\.[^.]+$/, '').slice(0, 140))
                    }
                  }}
                />
              </label>
              <label className="ens-import-title">
                Recording title
                <input
                  placeholder="Choose a local file"
                  value={title}
                  maxLength={140}
                  onChange={(e) => name(e.target.value)}
                />
              </label>
            </div>
            <p>
              {profile?.description} {profile?.tracks.map((t) => t.name).join(' · ')}
            </p>
            <div className="lib-form ens-import-options">
              <label>
                Key
                <select name="key" defaultValue="C major">
                  {[...keys, 'Cb major'].map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </label>
              <label>
                Meter
                <input name="meter" required defaultValue="4/4" maxLength={5} />
              </label>
              <label>
                Tempo · BPM
                <input name="bpm" type="number" placeholder="Detect" step="any" min={25} max={240} />
              </label>
              <label>
                A4 · Hz
                <input
                  name="tuning"
                  type="number"
                  required
                  defaultValue={440}
                  step="any"
                  min={300}
                  max={550}
                />
              </label>
              <label>
                Divisions per ♩
                <input name="subdivision" type="number" required defaultValue={4} min={1} max={32} />
              </label>
              <label>
                First bar · s
                <input name="first" type="number" required defaultValue={0} min={0} max={1800} step="any" />
              </label>
            </div>
            <div className="lib-form ens-import-options">
              <label className="ens-inline">
                <input type="checkbox" name="align" defaultChecked />
                Align to recorded attacks
              </label>
              {canSplit && (
                <label className="ens-inline">
                  <input
                    type="checkbox"
                    checked={separate}
                    disabled={!decoders?.demucs}
                    onChange={(e) => split(e.target.checked)}
                  />
                  {decoders?.demucs ? 'Separate with Demucs' : 'Install Demucs for separation'}
                </label>
              )}
              <button className="primary end" disabled={!file || !profile} type="submit">
                <AudioLines /> Transcribe
              </button>
            </div>
          </fieldset>
          {progress && (
            <div role="status" className="ens-progress">
              <progress max={100} value={progress.percent} />
              {progress.message} · {Math.round(progress.percent)}%
            </div>
          )}
        </form>
      )}
    </section>
  )
}
