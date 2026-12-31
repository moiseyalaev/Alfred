// Uses Alfred the way a person does, in a real browser, and compares what the screen says with Home Assistant
// and the logs. Needs `python -m evals.qa` running. See ../SKILL.md.
import { execSync } from 'node:child_process'
import { mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { basename, join } from 'node:path'

const STEER = process.env.QA_URL ?? 'http://127.0.0.1:8765'
export const OUT = process.env.QA_OUT ?? '/tmp/alfred-qa'

/** Ask the virtual home for something: a method of `Controls` in evals/qa.py, or of the sandbox. */
export async function steer(what, ...args) {
  const r = await fetch(STEER, { method: 'POST', body: JSON.stringify({ do: what, with: args }) })
  const { result, error } = await r.json()
  if (error) throw new Error(`${what}: ${error}`)
  return result
}

export const tool = (name, input = {}) => ({ tool: name, input })
export const says = (...turns) => steer('script', ...turns.map(t => [t].flat()))
export const stateOf = async (id) => (await steer('state', id)).state

export async function until(check, what, ms = 10000) {
  const end = Date.now() + ms
  for (;;) {
    const result = await check()
    if (result) return result
    if (Date.now() > end) throw new Error(`waited ${ms / 1000}s for ${what}`)
    await new Promise(r => setTimeout(r, 150))
  }
}

export function expect(isTrue, what) {
  if (!isTrue) throw new Error(what)
}
export const isState = (id, state, ms) => until(async () => await stateOf(id) === state, `${id} to be ${state} in Home Assistant`, ms)

function playwright() {
  const load = createRequire(import.meta.url)
  try { return load('playwright') } catch { /* installed for the whole computer */ }
  return load(join(execSync('npm root -g').toString().trim(), 'playwright'))
}

const { chromium, devices } = playwright()
let browser

/** Sign in and open Alfred, as someone on a computer or a phone. */
export async function open({ phone = false, member = false, path = '' } = {}) {
  const info = await steer('info')
  const who = member ? await steer('add_member') : info
  browser ??= await chromium.launch()
  const context = await browser.newContext(phone ? devices['Pixel 7'] : { viewport: { width: 1280, height: 800 } })
  context.setDefaultTimeout(5000)
  const page = await context.newPage()
  page.trouble = []
  page.on('console', m => m.type() === 'error' && page.trouble.push(`console: ${m.text()}`))
  page.on('pageerror', e => page.trouble.push(`page error: ${e.message}`))
  page.on('response', r => r.status() >= 400 && page.trouble.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`))
  await page.goto(`${info.app}/${path}`)
  await page.getByLabel('Username').fill(who.username)
  await page.getByLabel('Password').fill(who.password)
  page.trouble.length = 0 // the page asks who is signed in before anyone is
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('navigation', { name: 'Screens' }).waitFor()
  return page
}

export const goTo = (page, screen) => page.getByRole('navigation', { name: 'Screens' }).getByRole('button', { name: screen }).click()
export const box = (page) => page.locator('form textarea:visible')
export async function say(page, text) {
  await box(page).fill(text)
  await page.getByRole('button', { name: 'Send', exact: true }).click()
}
/** Wait for the end of the reply. */
export const answered = (page, ms = 60000) => page.waitForFunction(
  () => [...document.querySelectorAll('form textarea')].some(t => t.offsetParent && !t.disabled), null, { timeout: ms })
export async function menu(page, item) {
  await page.getByRole('button', { name: "Alfred's menu" }).click()
  await page.getByRole('button', { name: item }).click()
}

/** What is wrong with how the page is laid out, as far as a script can tell. */
const layout = (page) => page.evaluate(() => {
  const found = [], wide = document.documentElement.clientWidth // innerWidth grows with the page on a phone
  if (document.documentElement.scrollWidth > wide + 1) found.push(`the page is ${document.documentElement.scrollWidth - wide}px wider than the screen`)
  for (const b of document.querySelectorAll('button, input, textarea, [role=switch]')) {
    const r = b.getBoundingClientRect()
    if (!b.checkVisibility() || r.width === 0) continue
    const name = b.getAttribute('aria-label') || b.textContent.trim() || b.title || b.placeholder || b.labels?.[0]?.textContent.trim()
    if (!name) found.push(`a ${b.tagName.toLowerCase()} without a name: ${b.outerHTML.slice(0, 100)}`)
    let clip = b.parentElement // something inside a box that scrolls sideways can still be reached
    while (clip && getComputedStyle(clip).overflowX === 'visible') clip = clip.parentElement
    const scrolls = clip && clip !== document.documentElement && /auto|scroll/.test(getComputedStyle(clip).overflowX)
    if (!scrolls && (r.right > wide + 1 || r.left < -1)) found.push(`“${name}” sticks out of the screen`)
  }
  return found
})

mkdirSync(OUT, { recursive: true })
// The pictures of an earlier run would mislead
for (const name of readdirSync(OUT)) if (/^(\d\d-.*|sheet-\d+)\.png$|^report\.json$/.test(name)) rmSync(join(OUT, name))
const results = []
const only = process.argv.slice(2).find(a => !a.startsWith('-'))

/**
 * One thing a person does. `use` gets `shot(name)` for more pictures; one is always taken at the end.
 * `expects` is what this step causes on purpose, as patterns: other trouble in the browser or the logs is a finding.
 */
export async function step(name, page, use, { expects = [], reset = true } = {}) {
  if (only && !new RegExp(only, 'i').test(name)) return
  const file = name.toLowerCase().replace(/[^a-z0-9]+/g, '-')
  const result = { name, problems: [], shots: [] }
  const shot = async (part = '') => {
    const path = join(OUT, `${String(results.length + 1).padStart(2, '0')}-${file}${part && `-${part}`}.png`)
    await page.screenshot({ path })
    result.shots.push(path)
  }
  if (reset) await steer('reset')
  page.trouble.length = 0
  const mark = await steer('log_mark')
  const started = Date.now()
  try {
    await use({ shot })
  } catch (e) {
    result.problems.push(e.message.replace(/\x1b\[\d+m/g, '').split('\n').slice(0, 4).join(' '))
  }
  result.seconds = (Date.now() - started) / 1000
  await shot().catch(e => result.problems.push(`no picture: ${e.message}`))
  const { unused, errors, told } = await steer('script_left')
  if (unused) result.problems.push(`Alfred never asked for ${unused} of the scripted replies`)
  const unexpected = [...page.trouble, ...(await steer('log', mark)), ...errors].filter(t => !expects.some(e => e.test(t)))
  result.problems.push(...await layout(page).catch(() => []), ...unexpected)
  result.problems = [...new Set(result.problems)]
  if (result.problems.length) result.told = told // a tool that refused what was scripted is the script's mistake
  if (result.problems.length) { // so that what is still open doesn't make the next step fail, too
    await page.reload()
    await page.getByRole('navigation', { name: 'Screens' }).waitFor()
  }
  results.push(result)
  console.log(`${result.problems.length ? '✗' : '✓'} ${name} (${result.seconds.toFixed(1)}s)`)
  for (const p of result.problems) console.log(`    ${p.slice(0, 400)}`)
  for (const t of result.told ?? []) console.log(`    a tool told Claude: ${t.slice(0, 300)}`)
}

/** All pictures on a few sheets, which are quicker to look through than one by one. */
async function sheets() {
  const shots = results.flatMap(r => r.shots)
  const page = await (await browser.newContext({ viewport: { width: 1800, height: 100 } })).newPage()
  for (let i = 0; i * 9 < shots.length; i++) {
    const figures = shots.slice(i * 9, i * 9 + 9).map(path =>
      `<figure><img src="data:image/png;base64,${readFileSync(path, 'base64')}"><figcaption>${basename(path)}</figcaption></figure>`)
    await page.setContent(`<style>body{margin:8px;display:flex;flex-wrap:wrap;gap:8px;font:13px sans-serif}
      figure{margin:0}img{display:block;max-width:584px;height:365px;border:1px solid #999}</style>${figures.join('')}`)
    await page.screenshot({ path: join(OUT, `sheet-${i + 1}.png`), fullPage: true })
  }
}

/** Write report.json and the sheets, and close the browser. The exit code is 1 if anything was found. */
export async function finish() {
  const report = { memory: await steer('memory'), cost: await steer('cost'), results }
  writeFileSync(join(OUT, 'report.json'), JSON.stringify(report, null, 2))
  await sheets()
  await browser?.close()
  const bad = results.filter(r => r.problems.length).length
  console.log(`\n${results.length - bad} of ${results.length} without a problem. Memory in MB: ${JSON.stringify(report.memory)}. ${report.cost.join(' ')}\nPictures, sheets of them and report.json: ${OUT}`)
  process.exitCode = bad ? 1 : 0
}
