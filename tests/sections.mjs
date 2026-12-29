import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 760 } })
  page.setDefaultTimeout(7000)
  const click = (name) => page.getByRole('button', { name, exact: true }).click()
  await page.goto(process.env.URL)
  const title = page.locator('.project-select span')
  await title.waitFor()
  const original = await title.textContent()
  await title.evaluate((el) => {
    el.textContent = 'Long imported filename '.repeat(7)
  })
  for (const width of [930, 1151, 1280]) {
    await page.setViewportSize({ width, height: 760 })
    const settings = await page.getByRole('button', { name: 'Project settings' }).boundingBox()
    assert(settings.x + settings.width <= width, 'Project settings clipped at ' + width)
    assert(await title.evaluate((el) => el.clientWidth >= 100 && el.clientHeight < 30))
  }
  await title.evaluate((el, text) => {
    el.textContent = text
  }, original)
  await click('Ensembles')
  await page.getByLabel('Musical profile').selectOption('orchestra')
  await click('Create score')
  await click('Add note')
  const double = page.getByLabel('Double this note on')
  await double.selectOption('cl')
  const staff = page.getByLabel('Staff', { exact: true })
  assert.equal(await staff.inputValue(), 'cl')
  await double.selectOption('fl')
  await page.getByText('This unison is already present.').waitFor()
  const exportXml = async (scope) => {
    const download = page.waitForEvent('download')
    await page.getByLabel('Export ensemble').selectOption('musicxml' + scope)
    const path = await (await download).path()
    return readFile(path, 'utf8')
  }
  const part = await exportXml('/staff')
  assert.equal(part.match(/<score-part /g).length, 1)
  assert(part.includes('<chromatic>-2</chromatic>'))
  assert(part.includes('<step>D</step>'))
  const winds = await exportXml('/section')
  assert.equal(winds.match(/<score-part /g).length, 4)
  assert.equal(winds.match(/<pitch>/g).length, 2)
  await click('Undo')
  const all = await exportXml('')
  assert.equal(all.match(/<score-part /g).length, 15)
  assert.equal(all.match(/<pitch>/g).length, 1)
  console.log('Orchestral doubling, written transposition, staff and section extraction, and undo passed.')
} finally {
  await browser.close()
}
