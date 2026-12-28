#!/usr/bin/env node
/**
 * Use the app one step at a time from a terminal, the way a person would:
 * look at the page, click something, look again. The browser stays open
 * between commands, so a round, a streak or an admin sign-in carries on.
 * Start the app first with scripts/local.sh up. See docs/testing.md,
 * "Going through the app by hand".
 */
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import http from 'node:http'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HELP = `node scripts/browse.mjs <command>

  open [path]          load the site, for example: open "#admin"
  see                  the page as text: headings, buttons, fields, messages
  click <name>         click the button, link, tab or option with that name
  fill <label> <text>  type into the field with that label
  press <key>          press a key, for example Enter or ArrowDown
  shot <file.png>      screenshot of what's on screen (add --full for the whole page)
  size phone|desktop   360x740 with touch, or 1280x800 (starts as a new player)
  reset                forget everything saved in the browser: a new player
  problems             console errors and failed requests since the last time
  quit                 close the browser`

const SELF = fileURLToPath(import.meta.url)
const STATE = process.env.WHEREDID_LOCAL_DIR || '/tmp/wheredid-local'
const SOCKET = path.join(STATE, 'browser.sock')
const SITE = 'http://127.0.0.1:5173/'
const PREINSTALLED = '/opt/pw-browsers/chromium'
const ROLES = ['button', 'link', 'tab', 'option', 'radio', 'checkbox', 'switch', 'menuitem']

async function serve() {
  const require = createRequire(new URL('../frontend/package.json', import.meta.url))
  const { chromium, devices } = require('@playwright/test')
  const browser = await chromium.launch(
    fs.existsSync(PREINSTALLED) ? { executablePath: PREINSTALLED } : { channel: process.env.PLAYWRIGHT_CHANNEL }
  )
  const sizes = {
    phone: { ...devices['Pixel 5'], viewport: { width: 360, height: 740 }, screen: { width: 360, height: 740 } },
    desktop: { viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2 },
  }
  let size = 'phone'
  let page
  let problems = []
  let inFlight = new Set()

  async function newPlayer({ visit = true } = {}) {
    await page?.context().close()
    const context = await browser.newContext({
      ...sizes[size],
      timezoneId: 'America/New_York',
      locale: 'en-US',
      permissions: ['clipboard-read', 'clipboard-write'],
    })
    context.setDefaultTimeout(7000)
    page = await context.newPage()
    const requests = (inFlight = new Set())
    page.on('request', (r) => requests.add(r))
    page.on('requestfinished', (r) => requests.delete(r))
    page.on('requestfailed', (r) => requests.delete(r))
    page.on('console', (m) => m.type() === 'error' && problems.push(`console: ${m.text()}`))
    page.on('pageerror', (e) => problems.push(`uncaught: ${e.message}`))
    page.on('requestfailed', (r) => {
      const reason = r.failure()?.errorText
      // Leaving a page cancels what it was still loading; that's not a problem.
      if (reason !== 'net::ERR_ABORTED') problems.push(`failed: ${r.method()} ${r.url()} ${reason}`)
    })
    page.on('response', (r) => r.status() >= 400 && problems.push(`${r.status()}: ${r.request().method()} ${r.url()}`))
    if (visit) await page.goto(SITE)
  }

  /** The one visible match, exact names first. Two matches is an error, not a guess. */
  async function find(name) {
    for (const exact of [true, false]) {
      const byRole = ROLES.map((role) => page.getByRole(role, { name, exact }))
      const target = byRole.reduce((a, b) => a.or(b)).filter({ visible: true })
      const count = await target.count()
      if (count === 1) return target
      if (count > 1) throw new Error(`${count} things are called "${name}":\n${(await target.allInnerTexts()).join('\n')}`)
    }
    throw new Error(`nothing to click is called "${name}"; run "see" to look at the page`)
  }

  /** Wait until nothing has been loading for 300 ms, or for 7 s at most. */
  async function settle() {
    const giveUp = Date.now() + 7000
    for (let quiet = 0; quiet < 300 && Date.now() < giveUp; quiet = inFlight.size ? 0 : quiet + 50) {
      await new Promise((r) => setTimeout(r, 50))
    }
  }

  const see = async () => {
    await settle()
    return `${page.url()}\n${await page.locator('body').ariaSnapshot()}`
  }
  const commands = {
    open: async (where = '') => {
      // From a blank page, because changing only the #hash wouldn't load it again.
      await page.goto('about:blank')
      await page.goto(new URL(where, SITE).href)
      return see()
    },
    see,
    click: async (name) => {
      const target = await find(name)
      await target.click()
      return see()
    },
    fill: async (label, text) => {
      await page.getByLabel(label).or(page.getByPlaceholder(label)).filter({ visible: true }).fill(text)
      return see()
    },
    press: async (key) => {
      await page.keyboard.press(key)
      return see()
    },
    shot: async (file, full) => {
      await settle()
      await page.screenshot({ path: file, fullPage: full === '--full' })
      return `saved ${file}`
    },
    size: async (name) => {
      if (!Object.hasOwn(sizes, name)) throw new Error('size is phone or desktop')
      size = name
      await newPlayer()
      return see()
    },
    reset: async () => {
      await newPlayer()
      return see()
    },
    problems: async () => {
      const found = problems
      problems = []
      return found.length ? found.join('\n') : 'none'
    },
    quit: async () => {
      setTimeout(async () => {
        await browser.close()
        server.close()
        process.exit(0)
      }, 50)
      return 'closed'
    },
  }

  // `open` loads the site itself; loading it here too would use up the first
  // visit, which shows How to play.
  await newPlayer({ visit: process.argv[3] !== 'open' })
  const server = http.createServer(async (req, res) => {
    try {
      const chunks = []
      for await (const chunk of req) chunks.push(chunk)
      const [name, ...args] = JSON.parse(Buffer.concat(chunks).toString())
      if (!Object.hasOwn(commands, name)) throw new Error(`unknown command "${name}"\n${HELP}`)
      res.end(await commands[name](...args))
    } catch (error) {
      res.statusCode = 500
      // Playwright adds a long retry log after the first line.
      res.end(/Timeout \d+ms exceeded/.test(error.message) ? `${error.message.split('\n')[0]} Is a dialog in the way? Run "see".` : error.message)
    }
  })
  // Left behind if an earlier browser was killed.
  if (fs.existsSync(SOCKET)) fs.unlinkSync(SOCKET)
  // Only this user may drive the browser.
  process.umask(0o077)
  server.listen(SOCKET)
}

function send(args) {
  return new Promise((resolve, reject) => {
    const req = http.request({ socketPath: SOCKET, method: 'POST' }, async (res) => {
      let body = ''
      for await (const chunk of res) body += chunk
      resolve({ ok: res.statusCode === 200, body })
    })
    req.on('error', reject)
    req.end(JSON.stringify(args))
  })
}

async function main(args) {
  if (!args.length || args[0] === 'help') return console.log(HELP)
  if (args[0] === 'shot') {
    if (!args[1]) throw new Error('shot needs a file name')
    args[1] = path.resolve(args[1])
  }
  let reply = await send(args).catch(() => null)
  if (!reply) {
    if (args[0] === 'quit') return console.log('not open')
    fs.mkdirSync(STATE, { recursive: true })
    const logFile = path.join(STATE, 'browser.log')
    const log = fs.openSync(logFile, 'w')
    const child = spawn(process.execPath, [SELF, '--serve', args[0]], { detached: true, stdio: ['ignore', log, log] })
    child.unref()
    for (let i = 0; i < 100 && !reply; i++) {
      if (child.exitCode !== null) break
      await new Promise((r) => setTimeout(r, 200))
      reply = await send(args).catch(() => null)
    }
    if (!reply) throw new Error(`the browser didn't start (is the app up? scripts/local.sh up)\n${fs.readFileSync(logFile, 'utf8')}`)
  }
  if (!reply.ok) throw new Error(reply.body)
  console.log(reply.body)
}

if (process.argv[2] === '--serve') await serve()
else
  await main(process.argv.slice(2)).catch((error) => {
    console.error(error.message)
    process.exitCode = 1
  })
