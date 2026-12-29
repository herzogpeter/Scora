import { useState } from 'react'

export function LaterAnchor() {
  const [bar, setBar] = useState('')
  const [seconds, setSeconds] = useState('')
  return (
    <>
      <label>
        Later bar
        <input
          type="number"
          name="later_bar"
          min={2}
          max={4000}
          required={!!seconds}
          placeholder="Optional"
          value={bar}
          onChange={(e) => setBar(e.target.value)}
        />
      </label>
      <label>
        Later start · s
        <input
          type="number"
          name="later_time"
          min={0.001}
          max={1800}
          step="any"
          required={!!bar}
          placeholder="Optional"
          value={seconds}
          onChange={(e) => setSeconds(e.target.value)}
        />
      </label>
    </>
  )
}

export function readClock(form: FormData) {
  const number = (key: string) => Number(form.get(key) || 0)
  const first = number('first'),
    later_bar = number('later_bar'),
    later_time = number('later_time')
  if (later_bar && later_time <= first) throw Error('The later bar must start after the first bar.')
  return {
    first,
    later_bar,
    later_time,
    bpm: number('bpm'),
    subdivision: number('subdivision'),
    align: form.has('align'),
  }
}
