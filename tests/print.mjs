import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { chromium } from 'playwright'
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 1350, height: 800 } })
  page.setDefaultTimeout(8000)
  const click = (name) => page.getByRole('button', { name, exact: true }).click()
  await page.goto(process.env.URL)
  await page.locator('header .primary').click()
  await click('Page layout and PDF')
  await page.getByLabel('Paper size').selectOption('letter')
  await page.getByLabel('Staff size (pt)').fill('16')
  await page.getByLabel('Bars per system').selectOption('4')
  const breaks = page.getByLabel('Additional system breaks after bars')
  await breaks.fill('28')
  await click('Save layout')
  await page.getByRole('alert').waitFor()
  await breaks.fill('6, 13')
  const [render] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/export/pdf'), { timeout: 130000 }),
    click('Preview PDF'),
  ])
  if (render.status() === 200) {
    const iframe = page.locator('iframe[title="Engraved score preview"]')
    await iframe.waitFor()
    assert((await iframe.getAttribute('src')).startsWith('blob:'))
    const [file] = await Promise.all([page.waitForEvent('download'), click('Save PDF')])
    assert.equal((await readFile(await file.path())).slice(0, 5).toString(), '%PDF-')
  } else {
    assert.match((await render.json()).detail, /Install LilyPond/)
  }
  const [res] = await Promise.all([
    page.waitForResponse((r) => r.request().method() === 'PUT'),
    click('Save layout'),
  ])
  assert.deepEqual(res.request().postDataJSON().layout, {
    paper: 'letter',
    staff_size: 16,
    system_bars: 4,
    breaks: [6, 13],
  })
  await click('Undo')
  console.log('Print layout persistence and PDF handling OK')
} finally {
  await browser.close()
}
