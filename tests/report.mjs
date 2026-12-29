import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { chromium } from 'playwright'
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 1350, height: 800 } })
  page.setDefaultTimeout(5000)
  const click = (name) => page.getByRole('button', { name, exact: true }).click()
  await page.goto(process.env.URL)
  await click('Editorial report')
  const modal = page.getByRole('dialog')
  assert.match(await modal.innerText(), /6 open findings/)
  const [file] = await Promise.all([page.waitForEvent('download'), click('Save report')])
  assert(file.suggestedFilename().endsWith('.txt'))
  const report = await readFile(await file.path(), 'utf8')
  assert.match(report, /Bar 9, beat 3/)
  assert.match(report, /Gasparini/)
  assert.match(report, /https:/)
  await click('Done')
  console.log('Local editorial report export OK')
} finally {
  await browser.close()
}
