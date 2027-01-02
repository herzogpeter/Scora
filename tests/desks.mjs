import assert from 'node:assert/strict'
import { chromium } from 'playwright'

// An isolated acoustic calibration burst to exercise the recording path.
const rate = 22050
const buffer = Buffer.alloc(44 + rate * 2)
buffer.write('RIFF')
buffer.writeUInt32LE(buffer.length - 8, 4)
buffer.write('WAVEfmt ', 8)
;[16, 65537, rate, rate * 2, 16 * 65536 + 2].forEach((v, i) => buffer.writeUInt32LE(v, 16 + i * 4))
buffer.write('data', 36)
buffer.writeUInt32LE(buffer.length - 44, 40)
for (let i = 0; i < rate; i++) {
  const t = i / rate
  buffer.writeInt16LE(
    Math.round(14000 * Math.sin(2 * Math.PI * 440 * t) * Math.max(0, Math.min(1, t * 60, (0.9 - t) * 60))),
    44 + 2 * i
  )
}

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 1024, height: 760 } })
  page.setDefaultTimeout(10000)
  const field = (name) => page.getByLabel(name, { exact: true })
  const click = (name) => page.getByRole('button', { name, exact: true }).click()
  const clip = (name) => ({ name: name + '.wav', mimeType: 'audio/wav', buffer })
  await page.goto(process.env.URL)
  await click('Ensembles')
  await page.getByLabel('Recording profile').selectOption('orchestra')
  if (!(await page.locator('.import-roster').evaluate((el) => el.open)))
    await page.locator('.import-roster summary').first().click()
  await page.getByText('15 staves selected').waitFor()
  assert.equal(await page.locator('.ens-sections select').count(), 15)
  assert.equal(await page.locator('.ens-extras select').count(), 0)
  const extras = page.locator('.ens-extras input')
  assert.equal(await extras.count(), 2)
  await field('Flute desks').selectOption('4')
  await extras.last().check()
  await page.getByText('19 staves selected').waitFor()
  await click('Woodwinds')
  await page.getByText('4 staves selected').waitFor()
  assert.equal(await field('Flute desks').inputValue(), '1')
  assert(!(await extras.last().isChecked()))
  await click('Clear all')
  assert(await field('Flute desks').isDisabled())
  await extras.last().check()
  await field('Cello').check()
  await field('Violin I').check()
  await field('Violin I desks').selectOption('2')
  await field('Flute').check()
  await field('Flute desks').selectOption('3')
  await extras.first().check()
  await page.getByText('8 staves selected').waitFor()
  await field('Choose ensemble recording').setInputFiles(clip('mix'))
  await field('Tempo · BPM').fill('120')
  const stemSwitch = field('Use separate recordings for every selected part')
  await stemSwitch.check()
  assert.equal(await page.locator('.ens-stem-files input').count(), 8)
  await field('Flute · 2 recording').setInputFiles(clip('flute2'))
  await page.getByText('7 missing part recordings').waitFor()
  assert(await page.getByRole('button', { name: 'Transcribe', exact: true }).isDisabled())
  await stemSwitch.uncheck()
  await click('Transcribe')
  await page.locator('.ens-title').waitFor()
  const ids = await field('Staff')
    .locator('option')
    .evaluateAll((opts) => opts.map((o) => o.value))
  assert.deepEqual(ids, ['fl', 'fl_2', 'fl_3', 'vn1', 'vn1_2', 'vc', 'lead', 'kit'])
  console.log('Desk counts, optional parts, separate-recording guard and single-mix score order passed.')
} finally {
  await browser.close()
}
