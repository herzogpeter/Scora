// Only run against the dedicated temporary runner with live Codex disabled.
import assert from 'node:assert/strict'
import { chromium } from 'playwright'
const url = process.env.URL
assert(process.env.SCORA_DATA && /^http:\/\/127\.0\.0\.1:\d+$/.test(url))
const rate = 22050
const wav = Buffer.alloc(44 + rate * 4)
wav.write('RIFF')
wav.writeUInt32LE(wav.length - 8, 4)
wav.write('WAVEfmt ', 8)
;[16, 65537, rate, 2 * rate, 16 * 65536 + 2].forEach((v, i) => wav.writeUInt32LE(v, 16 + 4 * i))
wav.write('data', 36)
wav.writeUInt32LE(wav.length - 44, 40)
for (let i = 0; i < rate * 2; i++)
  wav.writeInt16LE(Math.round(10000 * Math.sin((2 * Math.PI * 440 * i) / rate)), 44 + 2 * i)
const browser = await chromium.launch({
  ...(process.env.PW_EXECUTABLE
    ? { executablePath: process.env.PW_EXECUTABLE }
    : { channel: process.env.PW_CHANNEL || 'chrome' }),
  headless: true,
})
try {
  const page = await browser.newPage()
  const btn = (name) => page.getByRole('button', { name, exact: true })
  const field = (name) => page.getByLabel(name, { exact: true })
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.setDefaultTimeout(8000)
  const runs = []
  await page.route('**/*', (route) => {
    const request = route.request()
    const u = new URL(request.url())
    if (u.origin !== url || /\/(review|phrases|ultra\/status)$/.test(u.pathname)) {
      errors.push('Unexpected network request')
      return route.abort()
    }
    if (u.pathname.endsWith('/run')) runs.push(request.headers()['x-scora-listen'])
    return route.continue()
  })
  const response = await page.goto(url)
  assert.equal(response.headers()['x-scora-test-provider'], 'fake')
  await btn('Ensembles').click()
  await page.getByRole('combobox', { name: 'Recording profile', exact: true }).selectOption('solo')
  assert.equal(await field('Transcription mode').inputValue(), 'local')
  await field('Choose ensemble recording').setInputFiles({
    name: 'Source.wav',
    buffer: wav,
    mimeType: 'audio/wav',
  })
  if (process.env.UX) {
    await page.evaluate(() => document.fonts.ready)
    await page.screenshot({ path: process.env.UX + '/import.png' })
  }
  await field('Audio scope').selectOption('clip')
  await field('Start · s').fill('0.5')
  await field('End · s').fill('1.5')
  for (const mode of ['quick', 'studio', 'meticulous']) {
    const before = runs.length
    await field('Transcription mode').selectOption(mode)
    if (process.env.UX && mode === 'studio') await page.screenshot({ path: process.env.UX + '/studio.png' })
    await btn('Prepare locally').click()
    await btn('Start Astra').waitFor()
    assert(await btn('Start Astra').isDisabled())
    assert.equal(runs.length, before)
    await page.getByLabel(/I authorize this material/).check()
    await btn('Start Astra').click()
    await btn('Open latest draft').waitFor()
    assert.equal(runs.length, before + 1)
    assert.equal(runs.at(-1), '1')
    if (mode !== 'meticulous') await btn('Close session').click()
  }
  await btn('Open latest draft').click()
  const verified = page.waitForResponse(
    (r) => r.url().includes('/transcriptions/verified/') && r.request().method() === 'POST'
  )
  await page.getByLabel(/Musician verified/).click()
  assert((await verified).ok())
  await page.waitForFunction(() => document.querySelector('.astra-check input')?.checked)
  await btn('Review locally').click()
  await btn('Saved Astra sessions').click()
  await page.locator('.astra .ens-cue').filter({ hasText: 'Meticulous' }).click()
  await btn('Compare latest draft').click()
  await btn('Hear Draft → Astra').click()
  await page.locator('.ens-passage strong').filter({ hasText: 'Astra' }).waitFor()
  await btn('Stop Draft → Astra').click()
  await btn('Close session').click()
  await page.getByText('Independent Astra reading', { exact: true }).click()
  await page.getByRole('combobox', { name: 'Review focus', exact: true }).selectOption('releases')
  await btn('Prepare passage').click()
  await page.getByLabel(/I authorize this material/).check()
  await btn('Start Astra').click()
  await btn('Compare latest draft').click()
  const changes = page.waitForResponse((r) => r.url().endsWith('/proposals'))
  await btn('Review changes').click()
  const res = await changes
  assert(res.ok(), await res.text())
  await btn('Accept all (1)').click()
  await btn('Undo').click()
  await page.getByRole('tab', { name: 'Notes' }).click()
  await btn('Fix passage').click()
  await btn('Compare versions').click()
  await page.getByText('Compare saved drafts').click()
  await btn('First draft').waitFor()
  await btn('Close passage').click()
  await page.waitForFunction(() => document.querySelector('.astra-check input')?.checked)
  await page.getByText('Saved locally', { exact: true }).waitFor()
  assert.equal(runs.length, 4)
  assert.deepEqual(errors, [])
  console.log('Temporary fake-provider checks passed for three listener modes, verification and rerun.')
} finally {
  await browser.close()
}
