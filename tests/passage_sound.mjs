// Verify the real comparison graph in an OfflineAudioContext. No speaker,
// library, instrument samples, microphone or network connections are needed.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { stripTypeScriptTypes } from 'node:module'
import { chromium } from 'playwright'

const sources = []
for (const file of [
  'ensembleTypes',
  'ensembleTiming',
  'passageTiming',
  'instrumentSound',
  'sampleLibrary',
  'passageAudio',
]) {
  const ts = await readFile(new URL('../ui/' + file + '.ts', import.meta.url), 'utf8')
  sources.push(
    stripTypeScriptTypes(ts)
      .replace(/^import .*$/gm, '')
      .replace(/^export /gm, '')
  )
}
const content = sources.join('\n')
if (process.argv.includes('--syntax-only')) {
  new Function(content)
  console.log('Offline audio test source parsed. No browser launched.')
  process.exit(0)
}

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage()
  await page.addScriptTag({ content })
  const result = await page.evaluate(async () => {
    const rate = 22050
    const audio = new OfflineAudioContext(1, rate * 3, rate)
    const mix = audio.createBuffer(1, rate, rate)
    const signal = mix.getChannelData(0)
    for (let i = 0; i < rate / 4; i++) signal[i] = 0.1 * Math.sin((2 * Math.PI * 220 * i) / rate)
    const plan = {
      tuning: 440,
      tracks: [{ id: 'one', family: 'other', program: 0, clef: 'treble' }],
      events: [{ start: 7.25, end: 7.625, pitch: 69, track: 'one', cents: 0, velocity: 96, technique: '' }],
    }
    const pulse = { bars: [{ meter: '2/4', start: 7, end: 8, pulses: [0.7], swing: 0.5 }] }
    const locate = schedule(
      audio,
      [
        { name: 'Together', recording: mix, plan },
        { name: 'Pulse', pulse },
      ],
      7,
      8
    )
    const data = (await audio.startRendering()).getChannelData(0)
    function rms(a, b) {
      const x = data.slice(Math.round(a * rate), Math.round(b * rate))
      return Math.sqrt(x.reduce((sum, v) => sum + v * v, 0) / x.length)
    }
    function hz(a, b) {
      let crossings = 0
      for (let i = Math.round(a * rate); i < Math.round(b * rate); i++)
        if (data[i] > 0 && data[i - 1] <= 0) crossings++
      return crossings / (b - a)
    }
    return {
      before: rms(0, 0.055),
      mix: rms(0.1, 0.29),
      synth: rms(0.39, 0.65),
      mixHz: hz(0.1, 0.28),
      synthHz: hz(0.39, 0.65),
      gap: rms(1.1, 1.35),
      down: rms(1.37, 1.4),
      off: rms(2.07, 2.1),
      straight: rms(1.85, 1.93),
      tail: rms(2.4, 2.95),
      cursor: locate(2.065).at,
    }
  })
  for (const key of ['before', 'gap', 'straight', 'tail']) assert(result[key] < 1e-6, JSON.stringify(result))
  for (const key of ['mix', 'synth', 'down', 'off']) assert(result[key] > 0.001, JSON.stringify(result))
  assert(Math.abs(result.mixHz - 220) < 8 && Math.abs(result.synthHz - 440) < 8, JSON.stringify(result))
  assert(Math.abs(result.cursor - 7.7) < 1e-8)
  console.log('Rendered mix, draft, A/B gap, measured click time and end silence passed.')
} finally {
  await browser.close()
}
