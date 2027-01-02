import assert from 'node:assert/strict'
import { chromium } from 'playwright'

// Repeated isolated calibration bursts with different registers, no source files.
const rate = 22050
const duration = 4
const wav = Buffer.alloc(44 + 2 * rate * duration)
wav.write('RIFF')
wav.writeUInt32LE(wav.length - 8, 4)
wav.write('WAVEfmt ', 8)
;[16, 65537, rate, rate * 2, 16 * 65536 + 2].forEach((v, i) => wav.writeUInt32LE(v, 16 + i * 4))
wav.write('data', 36)
wav.writeUInt32LE(wav.length - 44, 40)
for (let i = 0; i < rate * duration; i++) {
  const t = (i / rate) % 0.5
  const env = Math.max(0, Math.min(1, t * 75, (0.375 - t) * 90))
  const signal = Math.sin(2 * Math.PI * 440 * t) + 0.52 * Math.sin(2 * Math.PI * 147 * t)
  wav.writeInt16LE(Math.round(13000 * env * signal), 44 + 2 * i)
}
const browser = await chromium.launch({
  ...(process.env.PW_EXECUTABLE
    ? { executablePath: process.env.PW_EXECUTABLE }
    : { channel: process.env.PW_CHANNEL || 'chrome' }),
  headless: true,
})
try {
  const page = await browser.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.setDefaultTimeout(10000)
  const click = (name) => page.getByRole('button', { name, exact: true }).click()
  const field = (name) => page.getByLabel(name, { exact: true })
  await page.goto(process.env.URL)
  await click('Ensembles')
  const profile = page.getByLabel('Recording profile')
  const mode = field('Section separation')
  const toggle = field('Use separate recordings for every selected part')
  await profile.selectOption('piano')
  assert.equal(await mode.count(), 0)
  await profile.selectOption('orchestra')
  if (!(await page.locator('.import-roster').evaluate((el) => el.open)))
    await page.locator('.import-roster summary').first().click()
  assert.equal(await mode.inputValue(), 'listen')
  for (const value of ['fused', 'mix', 'sections', 'listen']) {
    await mode.selectOption(value)
    assert.equal(await mode.inputValue(), value)
    assert.equal(
      (await page.locator('#ens-section-help').textContent()).includes('approximations'),
      value !== 'mix'
    )
  }
  await toggle.check()
  assert.equal(await mode.count(), 0)
  await toggle.uncheck()
  const modes = []
  await page.route('**/api/ensemble/import', (route) => {
    const data = route.request().postDataBuffer().toString('latin1')
    modes.push(data.match(/name="section_mode"\r\n\r\n(\w+)/)[1])
    return route.continue()
  })
  const upload = async (action = 'Transcribe') => {
    await field('Choose ensemble recording').setInputFiles({
      name: 'calibration.wav',
      mimeType: 'audio/wav',
      buffer: wav,
    })
    await field('Tempo · BPM').fill('120')
    await click(action)
    await page.locator('.ens-title').waitFor({ timeout: 25000 })
  }
  await upload()
  const source = field('Recording source')
  await source.locator('optgroup[label="Estimated sections"]').waitFor({ state: 'attached' })
  const options = await source
    .locator('optgroup option')
    .evaluateAll((nodes) => nodes.map((n) => [n.value, n.label]))
  assert(options.length > 1)
  assert(options.some(([name]) => name === 'section-residual.wav'))
  for (const [file, label] of options) {
    assert.equal(label.toLowerCase(), file.slice('section-'.length, -4))
  }
  const [target] = options.find(([name]) => name !== 'section-residual.wav')
  await click('Play recording')
  await page.waitForFunction(() => document.querySelector('.ens-audio audio').currentTime > 0.2)
  const switchTo = async (name) => {
    const previous = await page.locator('.ens-audio audio').evaluate((a) => a.currentTime)
    await source.selectOption(name)
    await page.waitForFunction(
      ({ name, previous }) => {
        const player = document.querySelector('.ens-audio audio')
        return (
          player.src.endsWith('/' + name) &&
          !player.paused &&
          player.currentTime >= previous - 0.02 &&
          Math.abs(player.duration - 4) < 0.01
        )
      },
      { name, previous }
    )
  }
  await switchTo(target)
  await switchTo('section-residual.wav')
  await switchTo('audio.wav')
  await click('Pause recording')
  await page.getByRole('tab', { name: 'Review' }).click()
  await page.getByText('Check notes against audio', { exact: true }).click()
  await click('Check locally')
  await page.locator('.ens-audit-row').first().click({ timeout: 10000 })
  assert.equal(await page.locator('.ens-audit-row[aria-pressed=true]').count(), 1)
  await field('Order acoustic evidence').selectOption('pitch')
  await click('Library')
  await profile.selectOption('orchestra')
  if (!(await page.locator('.import-roster').evaluate((el) => el.open)))
    await page.locator('.import-roster summary').first().click()
  await mode.selectOption('fused')
  const mixSources = page.waitForResponse('**/api/ensemble/sources/*', { timeout: 25000 })
  await upload('Draft from mix only')
  const files = await (await mixSources).json()
  assert(files.includes('audio.wav'))
  assert(!files.some((file) => file.startsWith('section-')))
  await page.locator('.ens-audio audio').waitFor({ state: 'attached' })
  assert.equal(await source.locator('optgroup').count(), 0)
  assert.deepEqual(modes, ['listen', 'mix'])
  assert.deepEqual(errors, [])
  console.log('Single-mix section options, estimated tracks, live switching and mix-only mode passed.')
} finally {
  await browser.close()
}
