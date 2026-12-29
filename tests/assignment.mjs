import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const base = process.env.URL
assert(base, 'Run via npm run test:ui with an isolated project.')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1350, height: 800 } })
const button = (name) => page.getByRole('button', { name, exact: true })
const click = (name) => button(name).click()
const field = (part) => page.getByLabel(part + ' note 1', { exact: true })
const errors = []
const save = async (name) => {
  const [res] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/project/study') && r.request().method() === 'PUT'),
    click(name),
  ])
  assert.equal(res.status(), 200)
  assert(Array.isArray((await res.json()).flags))
  return res.request().postDataJSON().bars[0].parts
}
page.on('pageerror', (e) => errors.push(e))
page.setDefaultTimeout(5000)
try {
  await page.goto(base, { waitUntil: 'domcontentloaded' })
  await page.getByLabel('Bar number').fill('1')
  await page.getByLabel('Bar number').press('Enter')
  await click('Edit bar')
  const a = await field('Violin I').inputValue()
  const b = await field('Violin II').inputValue()
  assert.notEqual(a, b)
  await click('Staff assignment')
  await click('Select Violin I note 1')
  await page.keyboard.press('3')
  await button('Unpin note').waitFor()
  assert.equal(await field('Violin I').inputValue(), b)
  assert.equal(await field('Violin II').inputValue(), a)
  await click('Unpin note')
  await click('Pin note')
  const parts = await save('Apply changes')
  assert(parts[1][0].locked && parts[2][0].locked)
  assert.equal(parts[2][0].p, a)
  for (const staff of parts)
    assert.equal(
      staff.reduce((sum, n) => sum + n.d, 0),
      16
    )
  await click('Edit bar')
  await click('Staff assignment')
  await click('Select Violin II note 1')
  await click('Swap with Violin I')
  await page.waitForFunction(
    (p) => document.querySelector('input[aria-label="Violin I note 1"]').value === p,
    a
  )
  await click('Cancel')
  const original = await save('Undo')
  assert.equal(original[1][0].p, a)
  assert.equal(original[2][0].p, b)
  assert(!original[1][0].locked && !original[2][0].locked)
  assert.deepEqual(errors, [])
  console.log('Staff exchange, pin and undo OK')
} finally {
  await browser.close()
}
