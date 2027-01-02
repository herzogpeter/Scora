// Offline only. The temporary server emits a marker before any generation is allowed.
import assert from 'node:assert/strict'
import { chromium } from 'playwright'
const url = process.env.URL
assert(process.env.SCORA_DATA && /^http:\/\/127\.0\.0\.1:\d+$/.test(url))
const rate = 22050
const wav = Buffer.alloc(44 + rate * 8)
wav.write('RIFF')
wav.writeUInt32LE(wav.length - 8, 4)
wav.write('WAVEfmt ', 8)
;[16, 65537, rate, 2 * rate, 16 * 65536 + 2].forEach((v, i) => wav.writeUInt32LE(v, 16 + 4 * i))
wav.write('data', 36)
wav.writeUInt32LE(wav.length - 44, 40)
for (let i = 0; i < rate * 4; i++) {
  const t = i / rate
  const gain = Math.min(1, Math.max(0, 50 * Math.min((t % 1) - 0.11, 0.77 - (t % 1))))
  wav.writeInt16LE(Math.round(10000 * Math.sin(2 * Math.PI * 440 * t) * gain), 44 + 2 * i)
}
const browser = await chromium.launch({
  ...(process.env.PW_EXECUTABLE
    ? { executablePath: process.env.PW_EXECUTABLE }
    : { channel: process.env.PW_CHANNEL || 'chrome' }),
  headless: true,
})
const page = await browser.newPage({ viewport: { width: 1152, height: 840 } })
const btn = (name) => page.getByRole('button', { name, exact: true })
const field = (name) => page.getByLabel(name, { exact: true })
const card = page.locator('.lib-body > section').first()
const picture = async (name) => {
  if (process.env.UX) await card.screenshot({ path: process.env.UX + '/' + name + '.png' })
}
const errors = []
page.on('pageerror', (e) => errors.push(e.message))
let runs = 0
try {
  page.setDefaultTimeout(9000)
  await page.route('**/*', (route) => {
    const u = new URL(route.request().url())
    if (u.origin !== url || /\/(review|phrases|ultra\/status)$/.test(u.pathname)) {
      errors.push('Blocked ' + u.pathname)
      return route.abort()
    }
    if (u.pathname.endsWith('/run')) runs++
    return route.continue()
  })
  const res = await page.goto(url)
  assert.equal(res.headers()['x-scora-test-provider'], 'fake')
  await btn('Ensembles').click()
  await page.getByRole('combobox', { name: 'Recording profile', exact: true }).selectOption('solo')
  await field('Choose ensemble recording').setInputFiles({
    name: 'Practice.wav',
    buffer: wav,
    mimeType: 'audio/wav',
  })
  await field('Tempo · BPM').fill('120')
  await field('Audio scope').selectOption('clip')
  await field('Start · s').fill('1')
  await field('End · s').fill('2')
  await btn('Test my settings').click()
  assert.equal(await field('Start at · s').inputValue(), '1')
  await field('Start at · s').fill('0')
  await btn('Run test').click()
  await page.getByText(/inside your audio selection/).waitFor()
  await field('Start at · s').fill('1')
  await btn('Run test').click()
  await btn('Play draft').waitFor()
  assert.equal(runs, 0)
  await picture('local')
  await btn('Play original').click()
  await page.locator('.listen-rail').waitFor()
  await btn('Play draft').click()
  await btn('Stop draft').locator('.listen-rail').waitFor()
  await btn('Back to settings').click()
  assert.equal(await field('Start · s').inputValue(), '1')
  assert.equal(await field('End · s').inputValue(), '2')
  assert.equal(await field('Tempo · BPM').inputValue(), '120')
  await field('Audio scope').selectOption('all')
  await field('Transcription mode').selectOption('meticulous')
  await btn('Test my settings').click()
  await field('Start at · s').fill('1')
  await field('Length').selectOption('20')
  await picture('test')
  await btn('Prepare test').click()
  await btn('Start Astra').waitFor()
  assert.equal(runs, 0)
  assert(await btn('Start Astra').isDisabled())
  assert.match(await card.innerText(), /Source 1.000–4.000/)
  await page.getByLabel(/I authorize this material/).check()
  await btn('Start Astra').click()
  await btn('Play original').waitFor()
  assert(await btn('Stop transcription').isVisible())
  assert.equal(runs, 1)
  await picture('running')
  await page.getByText('What we heard').click()
  assert.match(await card.innerText(), /Matching notes 0 of 1/)
  assert(!/\d+%/.test(await page.locator('.listen-card').innerText()))
  await btn('Play original').click()
  await btn('Stop original').locator('.listen-rail').waitFor()
  await btn('Play draft').click()
  await btn('Stop draft').locator('.listen-rail').waitFor()
  await btn('Prepare whole recording').waitFor()
  assert.equal(runs, 1)
  await btn('Stop draft').click()
  await page.getByText('What we heard').click()
  await picture('complete')
  await page.setViewportSize({ width: 390, height: 800 })
  await picture('compact')
  assert(await card.evaluate((el) => el.scrollWidth <= el.clientWidth))
  await btn('Prepare whole recording').click()
  await btn('Start Astra').waitFor()
  assert.equal(runs, 1)
  assert(await btn('Start Astra').isDisabled())
  assert.match(await card.innerText(), /Source 0.000–4.000/)
  assert.match(await card.innerText(), /Meticulous/)
  await btn('Close session').click()
  await btn('Saved Astra sessions').click()
  await page.locator('.ens-cue').filter({ hasText: 'Settings test' }).click()
  await btn('Play draft').waitFor()
  assert.equal(await btn('Prepare whole recording').count(), 0)
  assert.equal(await btn('Test my settings').count(), 0)
  await btn('Close session').click()
  await field('Transcription mode').selectOption('quick')
  const long = Buffer.concat([wav.subarray(0, 44), ...Array(7).fill(wav.subarray(44))])
  long.writeUInt32LE(long.length - 8, 4)
  long.writeUInt32LE(long.length - 44, 40)
  await field('Choose ensemble recording').setInputFiles({
    name: 'Long.wav',
    buffer: long,
    mimeType: 'audio/wav',
  })
  await btn('Prepare locally').click()
  await page.getByLabel(/I authorize this material/).check()
  await btn('Start Astra').click()
  await btn('Open latest draft').waitFor()
  assert.equal(runs, 2)
  assert.equal(await page.locator('.listen-agreement').count(), 0)
  await btn('Play original').click()
  await btn('Stop original').locator('.listen-rail').waitFor()
  await field('Preview passage').selectOption('1')
  assert.match(await card.innerText(), /0:14–0:28/)
  assert(await btn('Play original').isVisible())
  const second = page.waitForResponse((r) => r.url().endsWith('/listen/1/1/draft'))
  await btn('Play draft').click()
  assert((await second).ok())
  await btn('Stop draft').locator('.listen-rail').waitFor()
  await btn('Close session').click()
  assert.deepEqual(errors, [])
  console.log(
    'Local decoder and in-progress Astra playback, clip limits, history, compact display and fresh consent passed.'
  )
} catch (e) {
  console.log(errors, (await card.innerText()).slice(-850))
  throw e
} finally {
  await browser.close()
}
