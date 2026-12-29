import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const base = process.env.URL
assert(base, 'Run via npm run test:ui using the isolated study.')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1350, height: 800 } })
page.setDefaultTimeout(5000)
const errors = []
page.on('pageerror', (e) => errors.push(e))
const click = (name) => page.getByRole('button', { name, exact: true }).click()
const field = (i) => page.getByLabel('Lyric for soprano note ' + i, { exact: true })
const save = async (name) => {
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/project/study') && r.request().method() === 'PUT'),
    click(name),
  ])
  assert.equal(response.status(), 200)
  return response.request().postDataJSON()
}
const project = async () => (await (await page.request.get(base + '/api/project/study')).json()).project
try {
  await page.goto(base)
  const original = await project()
  await page.getByLabel('Bar number').fill('1')
  await page.getByLabel('Bar number').press('Enter')
  await click('Edit bar')
  await click('Lyrics')
  assert.equal(await field(1).getAttribute('maxlength'), '80')
  await field(1).fill('test-1')
  await field(1).press('Tab')
  assert(await field(2).evaluate((el) => el === document.activeElement))
  await field(2).fill('test-2')
  await field(3).fill('test-3')
  // Turning a note into a rest removes its text field and draft syllable.
  await page.getByLabel('Soprano note 3', { exact: true }).fill('R')
  assert.equal(await field(3).count(), 0)
  await page.getByLabel('Soprano note 3', { exact: true }).fill(original.bars[0].parts[0][2].p)
  assert.equal(await field(3).inputValue(), '')
  const changed = await save('Apply changes')
  const soprano = changed.bars[0].parts[0]
  assert.deepEqual(
    soprano.slice(0, 3).map((n) => n.lyric),
    ['test-1', 'test-2', '']
  )
  assert(soprano[0].locked && soprano[1].locked)
  assert.deepEqual(
    soprano.map((n) => [n.p, n.d]),
    original.bars[0].parts[0].map((n) => [n.p, n.d])
  )
  assert.deepEqual((await project()).bars[0].parts[0], soprano)
  const engraved = page.locator('.score-lyric')
  await engraved.first().waitFor()
  assert.deepEqual(await engraved.allTextContents(), ['test-1', 'test-2'])
  const first = await engraved.first().boundingBox(),
    second = await engraved.last().boundingBox()
  assert(first.width > 0 && first.x + first.width <= second.x)
  await click('Edit bar')
  await click('Lyrics')
  assert.equal(await field(1).inputValue(), 'test-1')
  await click('Cancel')
  assert.deepEqual(await save('Undo'), original)
  await engraved.first().waitFor({ state: 'detached' })
  assert.deepEqual(errors, [])
  console.log('Lyrics entry, pitch retention, rests, engraving and undo OK')
} finally {
  await browser.close()
}
