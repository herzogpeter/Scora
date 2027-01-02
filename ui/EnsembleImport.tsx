import { useEffect, useState, type FormEvent } from 'react'
import { AudioLines, FileAudio } from 'lucide-react'
import type { Profile, EnsembleScore, Track } from './ensembleTypes'
import { json, keys } from './model'
import { LaterAnchor, readClock } from './RecordingClock'
import './ensembleAudio.css'
import { ModePicker, RemoteSettings, Sessions, prepareAstra, type Job, type Mode } from './AstraDesk'

const acceptedAudio = 'audio/*,video/*,.aif,.aiff,.flac,.ogg,.m4a'
const sectionOptions = [
  {
    key: 'listen',
    label: 'Mix with listening tracks',
    help: 'Transcribe the full mix and create section tracks for listening.',
  },
  {
    key: 'fused',
    label: 'Mix + section estimates',
    help: 'Transcribe using both the full mix and the estimated sections.',
  },
  {
    key: 'sections',
    label: 'Estimated sections only',
    help: 'Transcribe the estimated sections alone. Quiet lines can disappear.',
  },
  { key: 'mix', label: 'Mix only', help: 'Transcribe the original mix without creating listening tracks.' },
]
type Decoders = { profiles: string[]; demucs: boolean; split: string[]; extras?: Track[] }
type Progress = { percent: number; message: string; error?: string; score?: EnsembleScore }
type Props = {
  profiles: Profile[]
  busy: boolean
  launch: (fn: () => Promise<EnsembleScore>) => Promise<void>
}
function desks(track: Track) {
  return [
    track,
    ...[2, 3, 4].map((n) => ({ ...track, id: track.id + '_' + n, name: track.name + ' · ' + n })),
  ]
}
function OrchestraParts({
  tracks,
  extras,
  parts,
  change,
}: {
  tracks: Track[]
  extras: Track[]
  parts: string[]
  change: (ids: string[]) => void
}) {
  function row(t: Track, extra = false) {
    const ids = (extra ? [t] : desks(t)).map((part) => part.id)
    const enabled = parts.includes(t.id)
    const count = ids.filter((id) => parts.includes(id)).length
    function setCount(n: number) {
      change([...parts.filter((id) => !ids.includes(id)), ...ids.slice(0, n)])
    }
    return (
      <div className="ens-desk" key={t.id}>
        <label>
          <input type="checkbox" checked={enabled} onChange={(e) => setCount(e.target.checked ? 1 : 0)} />
          {t.name}
        </label>
        {!extra && (
          <select
            aria-label={t.name + ' desks'}
            title={'Number of written parts for ' + t.name}
            value={count || 1}
            disabled={!enabled}
            onChange={(e) => setCount(Number(e.target.value))}
          >
            {[1, 2, 3, 4].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        )}
      </div>
    )
  }
  const groups = [
    { name: 'Woodwinds', families: ['woodwind'] },
    { name: 'Brass', families: ['brass'] },
    { name: 'Timpani & harp', families: ['other'] },
    { name: 'Strings', families: ['strings', 'bass'] },
  ]
  return (
    <fieldset className="ens-orchestra">
      <legend>Instruments in this recording</legend>
      <div className="ens-presets">
        <button type="button" onClick={() => change(tracks.map((t) => t.id))}>
          Full orchestra
        </button>
        <button type="button" onClick={() => change([])}>
          Clear all
        </button>
        <span aria-live="polite">
          {parts.length
            ? parts.length + (parts.length === 1 ? ' staff' : ' staves') + ' selected'
            : 'Select at least one instrument'}
        </span>
      </div>
      <p>
        Choose a section or select instruments individually. Set the number of desks for each instrument. Each
        desk gets an independent staff.
      </p>
      <div className="ens-sections">
        {groups.map(({ name, families }) => {
          const section = tracks.filter((t) => families.includes(t.family))
          return (
            <div key={name}>
              <button
                type="button"
                title={'Select only ' + name.toLowerCase()}
                onClick={() => change(section.map((t) => t.id))}
              >
                {name}
              </button>
              {section.map((t) => row(t))}
            </div>
          )
        })}
      </div>
      {extras.length > 0 && (
        <div className="ens-extras">
          <strong>Optional parts</strong>
          {extras.map((t) => row(t, true))}
        </div>
      )}
    </fieldset>
  )
}
export function EnsembleImport({ profiles, busy, launch }: Props) {
  const [mode, setMode] = useState<Mode>('local')
  const [range, selectRange] = useState(false)
  const [job, setJob] = useState<Job>()
  const [preparing, prepare] = useState(false)
  const [problem, notice] = useState('')
  const local = mode === 'local'
  const [decoders, load] = useState<Decoders>()
  const [error, fail] = useState('')
  const [progress, report] = useState<Progress>()
  const [localJob, active] = useState('')
  const [stopping, stop] = useState(false)
  const [file, choose] = useState<File>()
  const [title, name] = useState('')
  const [chosen, select] = useState('')
  const [estimate, estimateTuning] = useState(false)
  const [fit, fitBeats] = useState(true)
  const [separate, split] = useState(false)
  const [parts, changeParts] = useState<string[]>()
  const [sectionMode, setSectionMode] = useState(sectionOptions[0])
  const [isolated, setIsolated] = useState(false)
  const [stems, attach] = useState<Record<string, File>>({})
  useEffect(() => {
    json<Decoders>('ensemble/decoders')
      .then(load)
      .catch((e) => fail(e.message))
  }, [])
  const available = profiles.filter((p) => decoders?.profiles.includes(p.id))
  const profile = available.find((p) => p.id === chosen) ?? available[0]
  const orchestra = profile?.id === 'orchestra'
  // Preserve orchestral score order independently of the order of clicks.
  const extras = decoders?.extras ?? []
  const selected = orchestra
    ? parts
      ? [...profile.tracks.flatMap(desks), ...extras].filter((t) => parts.includes(t.id))
      : profile.tracks
    : []
  const picked = selected.map((t) => t.id)
  const useIsolated = local && orchestra && isolated
  const unfilled = useIsolated ? picked.filter((id) => !stems[id]?.size).length : 0
  const missing = orchestra && (!picked.length || unfilled > 0)
  const canSplit = Boolean(profile && decoders?.split.includes(profile.id))
  function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!profile || !file || busy || missing) return
    const form = new FormData(e.currentTarget)
    const quick = (e.nativeEvent as SubmitEvent).submitter?.getAttribute('name') === 'quick'
    form.set('file', file)
    form.set('profile', profile.id)
    form.set('section_mode', orchestra && !useIsolated && !quick ? sectionMode.key : 'mix')
    if (orchestra) form.set('parts', JSON.stringify(picked))
    if (useIsolated) for (const id of picked) form.append('isolated', stems[id])
    form.set('title', title.trim() || 'Untitled recording')
    form.set('split', String(!!(!quick && separate && canSplit && decoders?.demucs)))
    if (estimate) form.set('tuning', '0')
    if (mode !== 'local') {
      if (preparing || job) return
      prepare(true)
      notice('')
      void prepareAstra(mode, form, orchestra ? picked : undefined)
        .then(setJob)
        .catch((e) => notice(e.message))
        .finally(() => prepare(false))
      return
    }
    void launch(async () => {
      for (const [key, value] of Object.entries(readClock(form))) form.set(key, String(value))
      const extra = useIsolated ? picked.reduce((total, id) => total + stems[id].size, 0) : 0
      if (file.size + extra > 1024 ** 3) throw Error('Choose recordings totaling up to 1 GiB.')
      report({ percent: 0, message: 'Opening recording…' })
      try {
        const { id } = await json<{ id: string }>('ensemble/import', { method: 'POST', body: form })
        active(id)
        while (true) {
          const task = await json<Progress>('ensemble/jobs/' + id, { cache: 'no-store' })
          if (task.error) throw Error(task.error)
          if (task.score) return task.score
          report(task)
          await new Promise((resolve) => setTimeout(resolve, 550))
        }
      } finally {
        report(undefined)
        active('')
        stop(false)
      }
    })
  }
  return (
    <section>
      <div className="lib-head">
        <AudioLines />
        Transcribe recording<span>{local ? 'Up to 30 min' : 'Up to 5 min selected'} · 1 GiB</span>
      </div>
      {error ? (
        <p role="alert">{error}</p>
      ) : (
        <form
          onSubmit={send}
          onInvalidCapture={(e) => {
            if (e.target instanceof HTMLElement) {
              let group = e.target.closest('details')
              while (group) {
                group.open = true
                group = group.parentElement?.closest('details') ?? null
              }
            }
          }}
        >
          <fieldset disabled={busy || !profile || preparing || !!job}>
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
                  accept={acceptedAudio}
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) {
                      if (file) attach({})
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
              {profile?.description} {!orchestra && profile?.tracks.map((t) => t.name).join(' · ')}
            </p>
            <div className="lib-form">
              <ModePicker
                mode={mode}
                change={(m) => {
                  setMode(m)
                  notice('')
                }}
              />
              <label>
                Audio scope
                <select
                  aria-label="Audio scope"
                  value={range ? 'clip' : 'all'}
                  onChange={(e) => selectRange(e.target.value === 'clip')}
                >
                  <option value="all">Whole recording</option>
                  <option value="clip">Selected passage</option>
                </select>
              </label>
              {range && (
                <>
                  <label>
                    Start · s
                    <input type="number" step="any" name="clip_start" defaultValue={0} min={0} required />
                  </label>
                  <label>
                    End · s<input type="number" step="any" name="clip_end" min={0.25} max={1800} required />
                  </label>
                </>
              )}
            </div>
            {range && <p>Only this excerpt is kept in the new score. Its clock starts at zero.</p>}
            {local && <p>On this computer · no account or AI allowance required.</p>}
            {orchestra && (
              <details className="import-disclosure import-roster">
                <summary>
                  Instruments and parts{' '}
                  <span>
                    {!picked.length
                      ? 'Choose at least one instrument'
                      : selected.length +
                        (selected.length === 1 ? ' staff' : ' staves') +
                        (useIsolated
                          ? unfilled
                            ? ' · ' + unfilled + ' files missing'
                            : ' · individual recordings'
                          : local
                            ? ' · ' + sectionMode.label
                            : '')}
                  </span>
                </summary>
                <OrchestraParts tracks={profile.tracks} extras={extras} parts={picked} change={changeParts} />
                {local && !isolated && (
                  <div className="lib-form">
                    <label>
                      Instrument model
                      <select aria-label="Instrument model" name="instrument_model" defaultValue="learned">
                        <option value="learned">Learned</option>
                        <option value="phrases">Follow all phrases</option>
                        <option value="classic">Classic</option>
                      </select>
                    </label>
                    <p style={{ flex: 2 }}>
                      Learned tracks connected phrases. Follow all phrases also considers isolated entries.
                      Classic uses the original range and timbre rules.
                    </p>
                  </div>
                )}
                {local && !isolated && (
                  <div className="lib-form">
                    <label>
                      Section separation
                      <select
                        aria-label="Section separation"
                        aria-describedby="ens-section-help"
                        name="section_mode"
                        value={sectionMode.key}
                        onChange={(e) => setSectionMode(sectionOptions[e.currentTarget.selectedIndex])}
                      >
                        {sectionOptions.map((o) => (
                          <option key={o.key} value={o.key}>
                            {o.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <p id="ens-section-help" style={{ flex: 2 }}>
                      {sectionMode.help}
                      {sectionMode.key !== 'mix' &&
                        ' Automatic sections are approximations and may contain other instruments.'}
                    </p>
                  </div>
                )}
                {local && (
                  <div className="ens-stems">
                    <label className="ens-stems-switch">
                      <input
                        type="checkbox"
                        checked={isolated}
                        onChange={(e) => setIsolated(e.target.checked)}
                      />
                      Use separate recordings for every selected part
                    </label>
                    {isolated && (
                      <>
                        <p>
                          Choose the full mix above for timing. Include leading silence so each part starts
                          with the mix and matches its length within 80 ms. The combined upload limit is 1
                          GiB.
                        </p>
                        <div className="ens-stem-files">
                          {selected.map((t) => (
                            <label key={t.id} className="outlined lib-file">
                              <b>{t.name}</b>
                              <span title={stems[t.id]?.name}>{stems[t.id]?.name ?? 'Choose file'}</span>
                              <input
                                type="file"
                                aria-label={t.name + ' recording'}
                                accept={acceptedAudio}
                                onChange={(e) => {
                                  const upload = e.target.files?.[0]
                                  if (upload) attach((old) => ({ ...old, [t.id]: upload }))
                                  e.target.value = ''
                                }}
                              />
                            </label>
                          ))}
                        </div>
                        {picked.length > 0 && (
                          <p role="status">
                            {unfilled
                              ? unfilled + ' missing part ' + (unfilled === 1 ? 'recording' : 'recordings')
                              : 'All parts attached'}
                            {!file && ' · Full mix required'}
                          </p>
                        )}
                      </>
                    )}
                  </div>
                )}
              </details>
            )}
            {mode !== 'local' ? (
              <>
                <p>
                  {mode === 'quick'
                    ? 'One draft and one revision.'
                    : mode === 'studio'
                      ? 'Deeper review for ensembles. A second opinion is optional.'
                      : 'Experimental. Compare independent readings before reconciling them.'}{' '}
                  Astra uses your Codex allowance only after you approve the passage.
                </p>
                <details className="import-disclosure" key={mode}>
                  <summary>Listening budget and musical guidance</summary>
                  <RemoteSettings mode={mode} />
                </details>
                <div className="lib-form">
                  <button type="submit" className="primary" disabled={!file || missing}>
                    {preparing ? 'Preparing…' : 'Prepare locally'}
                  </button>
                  <p>Check the selection and time limit before sending any audio.</p>
                </div>
              </>
            ) : (
              <>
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
                </div>
                <details className="import-disclosure import-advanced">
                  <summary>Timing, tuning and processing options</summary>
                  <div className="lib-form ens-import-options">
                    <label>
                      Local limit · min
                      <input
                        name="local_minutes"
                        type="number"
                        min={1}
                        max={480}
                        required
                        defaultValue={60}
                      />
                    </label>
                    <label>
                      A4 · Hz
                      <input
                        name="tuning"
                        disabled={estimate}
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
                      <input
                        name="first"
                        type="number"
                        required
                        defaultValue={0}
                        min={0}
                        max={1800}
                        step="any"
                      />
                    </label>
                  </div>
                  <div className="lib-form ens-import-options">
                    <label className="ens-inline">
                      <input
                        type="checkbox"
                        checked={estimate}
                        onChange={(e) => estimateTuning(e.target.checked)}
                      />
                      Estimate tuning near A440
                    </label>
                    {fit && <LaterAnchor />}
                  </div>
                  <div className="lib-form ens-import-options">
                    <label className="ens-inline">
                      <input
                        type="checkbox"
                        name="align"
                        checked={fit}
                        onChange={(e) => fitBeats(e.target.checked)}
                      />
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
                  </div>
                </details>
                <div className="lib-form">
                  <button className="primary" disabled={!file || !profile || missing} type="submit">
                    <AudioLines /> Transcribe
                  </button>
                  {orchestra && !useIsolated && sectionMode.key !== 'mix' && (
                    <button className="outlined" name="quick" type="submit" disabled={!file || missing}>
                      Draft from mix only
                    </button>
                  )}
                </div>
              </>
            )}
          </fieldset>
          {progress && (
            <div role="status" className="ens-progress">
              <progress max={100} value={progress.percent} />
              {progress.message} · {Math.round(progress.percent)}%
              {localJob && (
                <button
                  type="button"
                  className="link"
                  disabled={stopping}
                  onClick={() => {
                    stop(true)
                    void json('ensemble/jobs/' + localJob + '/stop', { method: 'POST' }).catch((e) => {
                      stop(false)
                      notice(e.message)
                    })
                  }}
                >
                  {stopping ? 'Stopping at next step…' : 'Stop transcription'}
                </button>
              )}
            </div>
          )}
        </form>
      )}
      {problem && <p role="alert">{problem}</p>}
      <Sessions initial={job} launch={launch} close={() => setJob(undefined)} />
    </section>
  )
}
