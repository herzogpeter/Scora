import { useState } from 'react'
import { LoaderCircle } from 'lucide-react'
import { Modal } from './Dialogs'
import { json, send, type Project } from './model'

export function LocalPass({
  p,
  save,
  close,
}: {
  p: Project
  save: (p: Project) => Promise<boolean>
  close: () => void
}) {
  const [step, grid] = useState(2)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Project>()
  const [error, warn] = useState('')
  const pins = p.bars.reduce((a, b) => a + b.parts.flat().filter((n) => n.locked).length, 0)
  async function begin() {
    setBusy(true)
    warn('')
    try {
      const next = await json<Project>('reanalyze/' + step, send(p))
      setResult(next)
    } catch (e) {
      warn((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const pitches = (b: Project['bars'][number]) =>
    JSON.stringify(b.parts.map((part) => part.map((n) => [n.p, n.d])))
  const count = result?.bars.filter((b, i) => pitches(b) !== pitches(p.bars[i])).length
  return (
    <Modal title="Reanalyze recording" close={busy ? undefined : close}>
      <div className="modal-body fields">
        <p>
          Run Basic Pitch on the saved audio using the current bar boundaries. This replaces unpinned notes
          throughout the project and keeps {pins} pinned notes or rests and manually edited figures.
        </p>
        {busy ? (
          <p role="status">
            <LoaderCircle className="spin" /> Analyzing locally…
          </p>
        ) : result ? (
          <p role="status">
            Pitch or duration changes in {count} of {p.bars.length} bars. Applying also updates confidence
            scores. You can undo this pass.
          </p>
        ) : (
          <label>
            Grid
            <select value={step} onChange={(e) => grid(+e.target.value)}>
              <option value={1}>Sixteenths</option>
              <option value={2}>Eighths</option>
              <option value={4}>Quarters</option>
            </select>
          </label>
        )}
        {error && <p className="error">{error}</p>}
      </div>
      <div className="actions">
        <button disabled={busy} onClick={close}>
          Cancel
        </button>
        {result ? (
          <button
            className="primary"
            disabled={busy}
            onClick={async () => {
              setBusy(true)
              if (await save(result)) close()
              setBusy(false)
            }}
          >
            Apply local pass
          </button>
        ) : (
          <button className="primary" disabled={busy} onClick={begin}>
            Run local pass
          </button>
        )}
      </div>
    </Modal>
  )
}
