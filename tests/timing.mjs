import assert from 'node:assert/strict'
import { chromium } from 'playwright'
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage()
  page.setDefaultTimeout(5000)
  const click = (name) => page.getByRole('button', { name, exact: true }).click()
  await page.goto(process.env.URL)
  await click('Edit bar')
  const start = page.locator('.edit input[type=number]').first()
  const before = Number(await start.inputValue())
  await click('Nudge start 10 ms')
  assert(Math.abs(Number(await start.inputValue()) - before - 0.01) < 0.001)
  await click('Apply changes')
  await page.locator('.toast').waitFor()
  await click('Edit bar')
  assert(Math.abs(Number(await start.inputValue()) - before - 0.01) < 0.001)
  await click('Cancel')
  await click('Undo')
  await click('Import audio')
  assert(await page.locator('[name=align]').isChecked())
  console.log('Shared boundary nudge OK')
} finally {
  await browser.close()
}
