// The headings a screen reader jumps between in the chat, on the harness's rows in a real browser.
import test from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { build } from 'esbuild'

const browser = [process.env.CHROME_BIN, 'google-chrome', 'chromium', 'microsoft-edge']
  .filter(Boolean).find((name) => spawnSync(name, ['--version']).status === 0)
const plugin = fileURLToPath(new URL('..', import.meta.url))

function mount({ ensureStyles, translate, renderChatHeadings, ChatNodeReader, rowText, headingTime, h, createRoot }) {
  window.addEventListener('error', (e) => { document.body.dataset.testError = e.message })
  ensureStyles()
  document.documentElement.setAttribute('data-nm-muse', '')
  window.EventSource = class { close() {} }
  const t = translate('de')
  const noon = new Date(); noon.setHours(14, 5, 0, 0)
  const day = 86_400_000
  const nodes = new Map()
  const flow = document.querySelector('[data-chat-flow]')
  const row = (key, kind, turn, html, at, attrs = '') => {
    nodes.set(key, kind === 'user' ? { time: at } : { data: { time: at } })
    flow.insertAdjacentHTML('beforeend', `<div data-chat-node-key="${key}" data-chat-flow-kind="${kind}" data-chat-turn="${turn}" ${attrs}>${html}</div>`)
    return flow.lastElementChild
  }
  const remote = (role, at, from, html = 'words') =>
    flow.insertAdjacentHTML('beforeend', `<div class="nm-remote nm-remote-${role}" data-nm-remote-at="${at}" data-nm-remote-from="${from}"><div>${html}</div><div class="nm-remote-from" aria-hidden="true">Von ${from}</div></div>`)
  const at = noon.getTime()
  remote('user', at - 2 * day, 'iPhone')
  remote('assistant', at - 2 * day, 'Puck', '<h2>Plan</h2><h3>Detail</h3>')
  remote('assistant', at - 2 * day + 1000, 'Puck')
  const user = row('u1', 'user', 1, '<p>Hallo</p>', at)
  // the harness folds the steps of a finished turn away; the skin keeps every block of the answer
  const first = row('a1', 'assistant-step', 1, '<p>Ich schaue nach.</p>', at + 60_000, 'hidden="until-found"')
  row('t1', 'tool-call', 1, '<div>date</div>', at + 60_000)
  row('e1', 'assistant-step', 1, '<p></p>', at + 60_000)
  const second = row('a2', 'assistant-step', 1, '<h1>A</h1><h3>B</h3><h6>C</h6>', at + 120_000)
  row('u2', 'user', 2, '<p>Und jetzt?</p>', at + 180_000, 'data-nm-asked="Linux-Rechner"')
  row('x2', 'turn-error', 2, '<p>Das Modell antwortet nicht.</p>', at + 240_000)
  document.body.insertAdjacentHTML('beforeend', '<div data-approval-key="k"><div><div>Wartet auf Freigabe</div><div>date</div></div></div><div data-question-key="q"><h2>Welche?</h2></div>')
  const height = flow.getBoundingClientRect().height
  const stop = renderChatHeadings(t)
  createRoot(document.getElementById('reader')).render(h(ChatNodeReader, { sessionId: 'main', useChat: (select) => select({ nodes }) }))
  const outline = () => [...document.querySelectorAll('h1, h2, h3, h4, h5, h6, [role=heading]')].map((e) => `${e.getAttribute('aria-level') ?? e.tagName[1]} ${e.textContent}`)
  setTimeout(() => {
    const result = { outline: outline(), older: headingTime(t, at - 2 * day), sameHeight: flow.getBoundingClientRect().height === height, words: rowText(user) }
    // the answer goes on: the heading over it must be the very same, untouched element
    const heading = first.firstElementChild
    let touched = 0
    new MutationObserver((m) => { touched += m.length }).observe(first, { childList: true, characterData: true, subtree: true })
    second.insertAdjacentHTML('beforeend', '<p>mehr</p>')
    second.after(row('a3', 'assistant-step', 1, '<p>Fertig.</p>', at + 300_000))
    setTimeout(() => {
      result.kept = first.firstElementChild === heading && touched === 0
      result.again = outline().filter((l) => l.startsWith('3 Puck')).length
      stop()
      result.left = document.querySelectorAll('.nm-chat-heading').length
      document.body.dataset.testResult = encodeURIComponent(JSON.stringify(result))
    }, 500)
  }, 800)
}

test('every message in the chat opens with one heading, an answer in several blocks with one', {
  skip: !browser && 'Set CHROME_BIN to run the browser regression',
}, async (t) => {
  const dir = await mkdtemp(join(tmpdir(), 'nm-chat-headings-'))
  t.after(() => rm(dir, { recursive: true, force: true }))
  await build({
    stdin: {
      resolveDir: plugin,
      contents: [
        "import { ensureStyles } from './src/client/styles.ts'",
        "import { createElement as h } from 'react'",
        "import { createRoot } from 'react-dom/client'",
        "import * as locales from './src/client/locales.ts'",
        "import { ChatNodeReader, headingTime, renderChatHeadings } from './src/client/ChatHeadings.ts'",
        "import { rowText } from './src/client/row-text.ts'",
        'const translate = (lang) => (key, values = {}) => (locales[lang][key] ?? key).replace(/\\{(\\w+)\\}/g, (_, k) => values[k]);',
        '(' + mount.toString() + ')({ ensureStyles, translate, h, createRoot, ChatNodeReader, headingTime, renderChatHeadings, rowText })',
      ].join('\n'),
    },
    outfile: join(dir, 'fixture.js'), bundle: true, minify: true, platform: 'browser',
    define: { 'process.env.NODE_ENV': '"production"' },
    plugins: [{ name: 'host-primitives', setup(b) {
      b.onResolve({ filter: /^@deepseek-ai\/dsh-client-ui-primitives$/ }, () => ({ path: 'ui', namespace: 'host' }))
      b.onLoad({ filter: /.*/, namespace: 'host' }, () => ({ contents: "export const Button = 'button', Modal = 'dialog'" }))
    } }],
  })
  const page = join(dir, 'fixture.html')
  await writeFile(page, '<meta charset="utf-8"><body><div data-conversation-content data-conversation-session="main"><div data-chat-flow></div></div><div id="reader"></div><script src="fixture.js"></script>')
  const output = execFileSync(browser, [
    '--headless', '--no-sandbox', '--disable-gpu', '--no-first-run', '--disable-dev-shm-usage',
    '--user-data-dir=' + join(dir, 'profile'), '--virtual-time-budget=4000', '--dump-dom', pathToFileURL(page).href,
  ], { encoding: 'utf8', timeout: 30_000, stdio: ['ignore', 'pipe', 'pipe'] })
  const captured = /data-test-result="([^"]+)"/.exec(output)
  assert.ok(captured, `the browser fixture did not finish: ${/data-test-error="([^"]*)"/.exec(output)?.[1] ?? 'no error'}`)
  const r = JSON.parse(decodeURIComponent(captured[1]))
  assert.deepEqual(r.outline, [
    '2 Chat mit Puck',
    `3 Du, vom iPhone, ${r.older}`, `3 Puck, ${r.older}`, '4 Plan', '5 Detail',
    '3 Du, 14:05', '3 Puck, 14:06', '4 A', '6 B', '6 C',
    '3 Du, vom Linux-Rechner, 14:08', '3 Fehler, 14:09',
    '3 Wartet auf Freigabe', '3 Welche?',
  ])
  assert.match(r.older, /^\d+\. \p{L}+ 14:05$/u, 'an older message names its day')
  assert.equal(r.sameHeight, true, 'the eye sees no difference')
  assert.equal(r.words, 'Hallo', 'a quote or a retry takes the words without the heading')
  assert.equal(r.kept, true, 'a reply being written leaves its heading alone')
  assert.equal(r.again, 2)
  assert.equal(r.left, 0)
})
