import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const base = process.env.URL
assert(base, 'Run via npm run test:ui with an isolated study.')
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL || 'chrome', headless: true })
const page = await browser.newPage({ viewport: { width: 1350, height: 800 } })
const click = (name) => page.getByRole('button', { name, exact: true }).click()
const errors = []
page.on('pageerror', (e) => errors.push(e))
page.setDefaultTimeout(5000)
const visible = page.locator('.finding-title')
const commit = async (name) => {
  const [res] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/project/study') && r.request().method() === 'PUT'),
    click(name),
  ])
  assert.equal(res.status(), 200)
  const report = await res.json()
  await page.waitForFunction(
    (n) => Number(document.querySelector('aside .count').textContent) === n,
    report.flags.length
  )
  return { project: res.request().postDataJSON(), report }
}
try {
  await page.goto(base)
  const { project, report } = await (await page.request.get(base + '/api/project/study')).json()
  await visible.first().waitFor()
  const levels = ['high', 'medium', 'low']
  for (const severity of levels) {
    await click('Filter findings')
    await click(severity[0].toUpperCase() + severity.slice(1))
    const count = report.flags.filter((f) => f.severity === severity).length
    assert.equal(await visible.count(), count)
  }
  await click('Clear severity filter')
  assert.equal(await visible.count(), report.flags.length)
  const repeated = report.flags.find((f) => report.flags.filter((x) => x.rule === f.rule).length > 1)
  assert(repeated)
  const select = async (flags) => visible.nth(flags.findIndex((f) => f.id === repeated.id)).click()
  await select(report.flags)
  const accepted = await commit('Accept as stylistic choice')
  assert.deepEqual(accepted.project.accepted, [repeated.id])
  assert.deepEqual(accepted.report.dismissed, [repeated])
  assert.equal(accepted.report.flags.length, report.flags.length - 1)
  await click('Saved choices')
  const restored = await commit('Restore finding')
  assert.deepEqual(restored.report.flags, report.flags)
  await select(restored.report.flags)
  const ignored = await commit('Ignore for this project')
  assert.deepEqual(ignored.project.ignored, [repeated.rule])
  assert.deepEqual(
    ignored.report.flags,
    report.flags.filter((f) => f.rule !== repeated.rule)
  )
  await click('Editorial report')
  assert.equal(await page.locator('.report-text').textContent(), ignored.report.editorial)
  await click('Done')
  await click('Saved choices')
  const unignored = await commit('Restore rule')
  assert.deepEqual(unignored.project, project)
  const again = await commit('Undo')
  assert.deepEqual(again.project.ignored, [repeated.rule])
  await click('Saved choices')
  const clean = await commit('Restore all')
  assert.deepEqual(clean.project, project)
  // An accepted item remains reversible when a later correction removes the evidence.
  await visible.nth(report.flags.findIndex((f) => f.rule === 'figures' && f.bar === 8)).click()
  await commit('Accept as stylistic choice')
  await click('Edit bar')
  await page.getByLabel('Figure at beat 3').fill('5/3')
  const corrected = await commit('Apply changes')
  assert.equal(corrected.report.dismissed.length, 0)
  await click('Saved choices')
  await page.getByText(/No longer flagged/).waitFor()
  const cleared = await commit('Restore all')
  assert.deepEqual(cleared.project.accepted, [])
  await commit('Undo')
  await commit('Undo')
  const study = await commit('Undo')
  assert.deepEqual(study.project, project)
  assert.deepEqual(errors, [])
  console.log('Editorial severity, acceptance, ignored rules, report, restore and undo OK')
} finally {
  await browser.close()
}
