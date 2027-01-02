import { chromium } from 'playwright'
import assert from 'node:assert/strict'

// A short isolated calibration signal, no external sample files.
const wav = Buffer.alloc(44 + 16000)
wav.write('RIFF')
wav.writeUInt32LE(wav.length - 8, 4)
wav.write('WAVEfmt ', 8)
;[16, 65537, 16000, 32000, 16 * 65536 + 2].forEach((v, i) => wav.writeUInt32LE(v, 16 + i * 4))
wav.write('data', 36)
wav.writeUInt32LE(16000, 40)
for (let i = 0; i < 8000; i++)
  wav.writeInt16LE(Math.round(6000 * Math.sin((2 * Math.PI * 261.63 * i) / 16000)), 44 + i * 2)

const browser = await chromium.launch({
  ...(process.env.PW_EXECUTABLE
    ? { executablePath: process.env.PW_EXECUTABLE }
    : { channel: process.env.PW_CHANNEL || 'chrome' }),
  headless: true,
})
try {
  const page = await browser.newPage()
  page.setDefaultTimeout(6000)
  await page.addInitScript(() => {
    const start = AudioBufferSourceNode.prototype.start
    window.sampleRates = []
    AudioBufferSourceNode.prototype.start = function (...params) {
      window.sampleRates.push(this.playbackRate.value)
      return start.apply(this, params)
    }
  })
  const click = (name) => page.getByRole('button', { name, exact: true }).click()
  const library = async () => {
    await page.goto(process.env.URL)
    await click('Ensembles')
    await page.getByLabel('Musical profile').selectOption('piano')
    await click('Create score')
    await click('Add note')
    await page.getByRole('tab', { name: 'Parts' }).click()
    await page.locator('.ens-samples summary').click()
  }
  await library()
  const file = page.getByLabel('Load sample')
  await file.setInputFiles({ name: 'calibration.wav', mimeType: 'audio/wav', buffer: wav })
  await page.getByText(/calibration.wav/).waitFor()
  await click('Save')
  await page.getByText('Saved locally', { exact: true }).waitFor()
  await library()
  await page.getByText(/calibration.wav/).waitFor()
  await click('Play score')
  await page.waitForFunction(() => window.sampleRates.length > 0)
  const rates = await page.evaluate(() => window.sampleRates)
  assert(rates[0] >= 0.5 && rates[0] <= 2)
  await click('Stop score')
  await page.locator('.ens-samples button').click()
  await page.getByText('Sample library · 0').waitFor()
  console.log('Sample upload, persistent mapping, live playback and removal passed.')
} finally {
  await browser.close()
}
