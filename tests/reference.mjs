import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const base = process.env.URL
assert(base && process.env.SCORA_DATA, 'Run with the isolated engine via npm run test:ui')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1120, height: 730 } })
page.setDefaultTimeout(12000)
const errors = []
page.on('pageerror', (e) => errors.push(e))
const button = (name) => page.getByRole('button', { name, exact: true })
const summary = button('Transcription accuracy and confidence')
const getProject = async (id) => (await (await page.request.get(base + '/api/project/' + id)).json()).project
const upload = (buffer) =>
  page
    .getByLabel('MusicXML file')
    .setInputFiles({ name: 'edition.musicxml', mimeType: 'application/xml', buffer })
async function run(action, path) {
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/' + path)),
    button(action).click(),
  ])
  if (!response.ok()) assert.fail((await response.text()).slice(0, 300))
  return response.json()
}
try {
  const p = await getProject('study')
  const xml = await page.request.post(base + '/api/export/musicxml', { data: p })
  assert(xml.ok())
  await page.goto(base)
  await summary.click()
  await button('MusicXML edition').click()
  await upload(Buffer.from('invalid MusicXML'))
  await page.getByRole('alert').waitFor()
  await upload(await xml.body())
  await page.getByLabel('Map Soprano').waitFor()
  const order = page.getByLabel('Performed order')
  await order.fill('3-1')
  await button('Compare edition').click()
  await page.getByText(/Use ascending ranges/).waitFor()
  await order.fill('1-8, 1–4, 10')
  const data = await run('Compare edition', 'accuracy')
  assert.equal(data.coverage.reference_bars, 13)
  const result = page.getByRole('region', { name: 'Edition agreement' })
  await result.waitFor()
  assert.match(await result.innerText(), /different lengths/)
  await order.fill('')
  assert(await result.isHidden())
  await page.getByText(/Bar anchors ·/).click()
  await button('Add anchor').click()
  await page.getByLabel('Performed bar', { exact: true }).fill('1')
  await page.getByLabel('Start in seconds', { exact: true }).fill('0')
  await button('Add anchor').click()
  await page.getByLabel('Performed bar', { exact: true }).last().fill('1')
  await button('Align to recording').click()
  await page.getByText('Use each anchor bar once.').waitFor()
  await button('Remove anchor 2').click()
  const preview = await run('Align to recording', 'reference/align')
  assert.equal(preview.project.starts[0], 0)
  assert.equal(preview.differences.length, 24)
  const rows = page.getByRole('region', { name: 'Alignment preview' }).locator('.accuracy-diff')
  await rows.first().waitFor()
  assert.equal(await rows.count(), 8)
  await button('Show more bars').click()
  assert.equal(await rows.count(), 24)
  assert.match(await rows.first().innerText(), new RegExp('Bar ' + preview.differences[0].bar))
  await rows.first().click()
  await page.getByLabel('Edition alignment recording').evaluate((audio) => audio.pause())
  assert.deepEqual(await getProject('study'), p)
  const out = await run('Save aligned copy', 'reference/copy')
  assert.notEqual(out.id, 'study')
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  assert.match(await summary.innerText(), /Unverified/)
  assert.deepEqual(await getProject('study'), p)
  const copy = await getProject(out.id)
  assert.equal(copy.model, 'Aligned edition')
  assert.equal(copy.bars.length, 24)
  assert.deepEqual(copy.starts, preview.project.starts)
  assert.deepEqual(errors, [])
  console.log('MusicXML comparison, repeats, anchors, preview and non-destructive aligned copy OK')
} finally {
  await browser.close()
}
