import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const base = process.env.URL
assert(base, 'Run via npm run test:ui with an isolated project.')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1350, height: 800 } })
const button = (name) => page.getByRole('button', { name, exact: true })
const click = (name) => button(name).click()
const style = page.getByLabel('Continuo style')
const pitches = page.getByLabel('Keyboard pitches')
const preview = async (fn) => {
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/continuo/0')),
    fn(),
  ])
  assert.equal(response.status(), 200)
  await page.locator('.continuo-timeline[aria-busy=false]').waitFor()
  return response.json()
}
const commit = async (name) => {
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/project/study') && r.request().method() === 'PUT'),
    click(name),
  ])
  assert.equal(response.status(), 200)
  return [response.request().postDataJSON(), await response.json()]
}
const errors = []
page.on('pageerror', (e) => errors.push(e))
page.setDefaultTimeout(5000)
try {
  await page.goto(base)
  const original = (await (await page.request.get(base + '/api/project/study')).json()).project
  await page.getByLabel('Bar number').fill('1')
  await page.getByLabel('Bar number').press('Enter')
  await click('Edit bar')
  const initial = await preview(() => click('Continuo realization'))
  assert.equal(await style.inputValue(), 'simple')
  assert.equal(await pitches.inputValue(), initial[0][2].join(' '))
  await preview(() => page.getByLabel('Include keyboard staff in engraved exports').check())
  for (const texture of ['full', 'sparse', 'french', 'italian']) {
    const sequence = await preview(() => style.selectOption(texture))
    assert.equal(
      sequence.reduce((sum, [, d]) => sum + d, 0),
      16
    )
    assert.equal(await pitches.inputValue(), sequence[0][2].join(' '))
  }
  await pitches.fill('C#4 Db4')
  await click('Set chord')
  await page.getByText(/one to six distinct pitches/).waitFor()
  await pitches.fill('F4 A4 D5')
  const manual = await preview(() => click('Set chord'))
  assert.deepEqual(manual[0][2], ['F4', 'A4', 'D5'])
  await page.getByLabel('Keyboard beat').selectOption('4')
  const silent = await preview(() => click('Silence'))
  assert.deepEqual(silent[1], [4, 4, []])
  const reset = await preview(() => click('Reset'))
  assert.equal(reset[0][1], 8)
  await pitches.fill('F4, A4, D5')
  await preview(() => pitches.press('Enter'))
  await click('Keyboard at beat 3')
  await preview(() => click('Silence'))
  const [project, report] = await commit('Apply changes')
  assert.equal(project.continuo_style, 'italian')
  assert.equal(project.print_keyboard, true)
  assert.deepEqual(project.bars[0].keyboard, { 0: ['F4', 'A4', 'D5'], 4: ['F4', 'A4', 'D5'], 8: [] })
  assert.deepEqual(project.bars[0].parts, original.bars[0].parts)
  assert.deepEqual(project.bars[0].figures, original.bars[0].figures)
  assert.equal(report.keyboard_events[0].length, 6)
  assert(report.keyboard_events[0][1][0] > 0)
  await click('Edit bar')
  await preview(() => click('Continuo realization'))
  assert.equal(await style.inputValue(), 'italian')
  assert.equal(await pitches.inputValue(), 'F4 A4 D5')
  await click('Cancel')
  const [undone] = await commit('Undo')
  assert.deepEqual(undone, original)
  assert.deepEqual(errors, [])
  console.log('Continuo generation, manual chords, silence, reset, synthesis and undo OK')
} finally {
  await browser.close()
}
