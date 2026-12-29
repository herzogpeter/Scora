import { useEffect, useState } from 'react'
import { addSample, loadSamples, removeSample, zones } from './sampleLibrary'
import type { Track } from './ensembleTypes'
import { pitchName } from './EnsembleSheet'

export function SamplePanel({ track }: { track: Track }) {
  const [root, setRoot] = useState(track.family === 'drums' ? '36' : '60')
  const [items, setItems] = useState(zones(track))
  const [status, setStatus] = useState('')
  const [busy, setBusy] = useState(false)
  async function run(op: Promise<unknown>) {
    setBusy(true)
    try {
      await op
      setItems(zones(track))
      setStatus('')
    } catch (e) {
      setStatus((e as Error)?.message || 'Sample storage is unavailable here.')
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    void run(loadSamples())
  }, [])
  return (
    <details className="ens-samples">
      <summary>Sample library · {items.length}</summary>
      <p>
        Local to this browser. Shared by all {track.family} parts on program {track.program}. Choose a single
        note at A440. Adding the same root replaces it.
      </p>
      <label>
        Root MIDI key
        <input type="number" min={0} max={127} value={root} onChange={(e) => setRoot(e.target.value)} />
      </label>
      <label>
        Load sample
        <input
          type="file"
          accept="audio/*"
          disabled={busy || !root}
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (f) void run(addSample(track, Number(root), f))
            e.target.value = ''
          }}
        />
      </label>
      {status && <p role="alert">{status}</p>}
      {items.map((z) => (
        <div key={z.id}>
          {pitchName(z.root)} · {z.name}{' '}
          <button disabled={busy} onClick={() => void run(removeSample(z.id))}>
            Remove
          </button>
        </div>
      ))}
    </details>
  )
}
