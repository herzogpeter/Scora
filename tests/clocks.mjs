import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { stripTypeScriptTypes } from 'node:module'
import { chromium } from 'playwright'

const ts = async (filename) =>
  stripTypeScriptTypes(await readFile(new URL('../ui/' + filename + '.ts', import.meta.url), 'utf8'))
const source =
  (await ts('ensembleTypes')) +
  '\n' +
  (await ts('ensembleTiming')).replace(/import.*from '\.\/ensembleTypes'/, '')
const { warp, lengthOf } = await import(
  'data:text/javascript;base64,' + Buffer.from(source).toString('base64')
)
for (const meter of ['4/4', '7/8', '6/8']) {
  const beats = Number(meter.split('/')[0])
  const pulses = Array.from({ length: beats - 1 }, (_, n) => ((n + 1) / beats) ** 1.1)
  for (const swing of [0.5, 0.67, 0.75]) {
    const b = { meter, pulses, swing }
    for (let i = 0; i <= 250; i++) {
      const q = (lengthOf(meter) * i) / 250
      assert(Math.abs(warp(b, warp(b, q), true) - q) < 1e-8)
    }
  }
}
assert.equal(warp({ meter: '4/4', swing: 0.5, pulses: [0.2, 0.48, 0.79] }, 1), 0.8)

// Four seconds of isolated tuning bursts. Import and refit through the real local service.
const rate = 22050
const wav = Buffer.alloc(44 + rate * 8)
wav.write('RIFF')
wav.writeUInt32LE(wav.length - 8, 4)
wav.write('WAVEfmt ', 8)
;[16, 65537, rate, rate * 2, 16 * 65536 + 2].forEach((v, i) => wav.writeUInt32LE(v, 16 + i * 4))
wav.write('data', 36)
wav.writeUInt32LE(wav.length - 44, 40)
for (let i = 0; i < 4 * rate; i++) {
  const t = (i / rate) % 0.5
  const env = Math.max(0, Math.min(1, t * 100, (0.38 - t) * 100))
  wav.writeInt16LE(Math.round(16000 * env * Math.sin(2 * Math.PI * 443 * t)), 44 + 2 * i)
}

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage()
  page.setDefaultTimeout(8000)
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  const button = (name) => page.getByRole('button', { name, exact: true })
  const field = (name) => page.getByLabel(name, { exact: true })
  await page.goto(process.env.URL)
  await button('Ensembles').click()
  await page.getByLabel('Recording profile').selectOption('solo')
  await field('Choose ensemble recording').setInputFiles({
    name: 'Calibration.wav',
    buffer: wav,
    mimeType: 'audio/wav',
  })
  await field('Tempo · BPM').fill('120')
  await field('Estimate tuning near A440').check()
  assert(await field('A4 · Hz').isDisabled())
  await field('Later bar').fill('2')
  assert.equal(await field('Later start · s').evaluate((el) => el.checkValidity()), false)
  await field('Later start · s').fill('2')
  await page.route('**/ensemble/import', (route) => route.continue())
  const submit = page.waitForRequest((r) => r.url().endsWith('/ensemble/import'))
  await button('Transcribe').click()
  const body = (await submit).postDataBuffer().toString('latin1')
  for (const [name, value] of [
    ['tuning', 0],
    ['later_bar', 2],
    ['later_time', 2],
  ]) {
    assert(body.includes('name="' + name + '"\r\n\r\n' + value + '\r\n'))
  }
  await page.getByRole('tab', { name: 'Rhythm' }).click()
  await page.getByText('Refit recording grid').click()
  const clocks = page.waitForResponse((r) => r.url().includes('/ensemble/clocks/'))
  await button('Compare clocks').click()
  const options = await (await clocks).json()
  assert(options.length)
  await page.locator('.ens-regrid button.link').first().click()
  assert.equal(Number(await field('Grid tempo · BPM').inputValue()), options[0].bpm)
  await field('Grid meter').fill('3/4')
  await field('Grid tempo · BPM').fill('90')
  await field('First start · s').fill('0')
  await field('Align to recorded attacks').uncheck()
  const submitted = page.waitForResponse((r) => r.url().endsWith('/ensemble/regrid'))
  await button('Rebuild beat grid').click()
  const response = await submitted,
    data = await response.json()
  assert.equal(response.status(), 200, JSON.stringify(data.detail))
  const sent = response.request().postDataJSON()
  assert.equal(sent.later_time, 0)
  assert.equal(sent.later_bar, 0)
  assert.equal(sent.align, false)
  assert(sent.score.captured)
  assert.equal(data.bars[0].meter, '3/4')
  assert.equal(data.bars[0].bpm, 90)
  await page.getByText(/Beat grid updated/).waitFor()
  await button('Undo').click()
  await page.waitForFunction(() => document.querySelector('.ens-regrid input[type=text]').value === '4/4')
  assert.deepEqual(errors, [])
  console.log('Pulse and swing inversion, tuning and anchors, clock alternatives, regrid and undo passed.')
} finally {
  await browser.close()
}
