import assert from 'node:assert/strict'
import { chromium } from 'playwright'
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
try {
  const page = await browser.newPage({ viewport: { width: 1350, height: 800 } })
  page.setDefaultTimeout(5000)
  const click = (name) => page.getByRole('button', { name, exact: true }).click()
  await page.goto(process.env.URL)
  await page.getByLabel('Bar number').fill('1')
  await page.getByLabel('Bar number').press('Enter')
  await click('Edit bar')
  await click('Ornaments and timing')
  await page.getByLabel('Expression staff').selectOption('1')
  await page.getByLabel('Expression note').selectOption('1')
  await page.getByLabel('Onset offset').press('ArrowRight')
  await page.getByLabel('Ornament style').selectOption('custom')
  await page.getByLabel('Trill speed').press('ArrowRight')
  await page.getByLabel('Appoggiatura length').press('ArrowLeft')
  await page.getByLabel('Ornament style').selectOption('florid')
  await page.locator('.ornament-buttons button').first().click()
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.request().method() === 'PUT'),
    click('Apply changes'),
  ])
  assert.equal(response.status(), 200)
  const { bars, ornament_style } = response.request().postDataJSON()
  assert.equal(ornament_style, 'florid')
  assert.equal(response.request().postDataJSON().ornament_rate, 10)
  assert.equal(response.request().postDataJSON().ornament_lean, 49)
  assert.equal(bars[0].parts[1][1].shift, 0.01)
  assert.equal(bars[0].parts[1][1].ornament, 'trill')
  await page.locator('.ornament-mark').first().waitFor()
  assert((await response.json()).performance[0].filter((e) => e[0] === 1).length > bars[0].parts[1].length)
  await click('Undo')
  await page.locator('.ornament-mark').first().waitFor({ state: 'detached' })
  console.log('Expression editing and synth events OK')
} finally {
  await browser.close()
}
