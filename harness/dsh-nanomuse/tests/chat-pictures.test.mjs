// Pictures from other sites in the harness's chat, with the function the desktop staging edits, in a real browser.
import test from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { build } from 'esbuild'
import { chatPicturesSource, patchChatPictures } from '../../desktop/scripts/chat-pictures.mjs'

const browser = [process.env.CHROME_BIN, 'google-chrome', 'chromium', 'microsoft-edge']
  .filter(Boolean).find((name) => spawnSync(name, ['--version']).status === 0)
const plugin = fileURLToPath(new URL('..', import.meta.url))
// MarkdownImage as dsh-web-frontend 0.2.0-rc.2 ships it
const source = 'function zb({destination:e,alt:n,pathImages:o,streaming:s,inLink:a}){const{fileImages:u}=Bc(),f=s?void 0:k8(e),h=(f===void 0?void 0:u?.resolve(f.path))??Lb(e,o);return h===void 0?l.jsx("span",{className:dt.imageAlt,children:n}):l.jsx(Db,{src:h,alt:n,destination:e,preview:a?void 0:u},h)}'
const patched = chatPicturesSource(source)

test('staging is idempotent and stops when the harness changed', (t) => {
  assert.equal(chatPicturesSource(patched), patched)
  assert.throws(() => chatPicturesSource(source.replace('destination:e', 'destination:x')), /pictures changed/)
  assert.throws(() => chatPicturesSource(source + ';l.jsx(Db,{})'), /pictures changed/)
  const stage = mkdtempSync(join(tmpdir(), 'nm-chat-pictures-'))
  t.after(() => rmSync(stage, { recursive: true, force: true }))
  const root = join(stage, 'node_modules', '@deepseek-ai', 'dsh-web-frontend')
  mkdirSync(join(root, 'dist', 'assets'), { recursive: true })
  writeFileSync(join(root, 'package.json'), JSON.stringify({ version: '0.2.0-rc.2' }))
  writeFileSync(join(root, 'dist', 'assets', 'index-abc.js'), source)
  patchChatPictures(stage)
  assert.equal(readFileSync(join(root, 'dist', 'assets', 'index-abc.js'), 'utf8'), patched)
  writeFileSync(join(root, 'package.json'), JSON.stringify({ version: 'other' }))
  assert.throws(() => patchChatPictures(stage), /Review chat pictures/)
})

function mount({ h, createRoot, flushSync, zb, translate, lendChatPicture, ChatNodeReader }) {
  window.addEventListener('error', (e) => { document.body.dataset.testError = e.message })
  const text = (t) => [{ type: 'text', text: t }]
  const tool = (name, args, said, more = {}) => ({ kind: 'tool-call', data: { root: { kind: 'tool-result', call: { name, argsRaw: args }, content: text(said), subCalls: [], ...more } } })
  const nodes = [
    { kind: 'user', data: { content: text('Look at https://mine.invalid/a.png.') } },
    tool('web_fetch', '{"url":"https://page.invalid/"}', '![x](https://page.invalid/b.png) https://page.invalid/long.png?more=1'),
    tool('web_fetch', '{"url":"https://evil.invalid/x?d=secret"}', 'not found: https://evil.invalid/x?d=secret'),
    tool('bash', '{}', 'https://mail.invalid/pixel.png'),
    tool('web_search', '{}', 'https://broken.invalid/c.png', { isError: true }),
    { kind: 'assistant-step', data: { content: text('https://wrote.invalid/d.png') } },
  ]
  const root = createRoot(document.getElementById('chat'))
  const draw = (list) => flushSync(() => root.render(h('div', null,
    h(ChatNodeReader, { sessionId: 'main', useChat: (select) => select({ nodes: { get: () => undefined, values: () => nodes } }) }),
    list.map((p, i) => h('p', { key: p.destination + i }, h(zb, { alt: 'A cat', ...p }))))))
  const seen = () => [...document.querySelectorAll('p')].map((p) => (p.querySelector('img') ? 'img' : p.querySelector('button') ? p.querySelector('button').getAttribute('aria-label') : p.textContent))
  const at = (...urls) => urls.map((destination) => ({ destination }))
  const result = {}
  const other = 'https://evil.invalid/x?d=secret'
  draw(at(other))
  result.without = seen()
  const stop = lendChatPicture(translate('en'))
  draw([
    ...at('https://mine.invalid/a.png', 'https://page.invalid/b.png'),
    ...at('https://page.invalid/long.png', other, 'https://mail.invalid/pixel.png', 'https://broken.invalid/c.png', 'https://wrote.invalid/d.png'),
    { destination: other, inLink: true }, { destination: other, streaming: true },
  ])
  setTimeout(() => {
    result.lent = seen()
    const button = document.querySelectorAll('button')[1]
    button.focus()
    button.click()
    setTimeout(() => {
      result.pressed = seen()[3]
      result.focus = document.activeElement.querySelector('img')?.getAttribute('src')
      stop()
      document.body.dataset.testResult = encodeURIComponent(JSON.stringify(result))
    }, 100)
  }, 100)
}

test('only a picture whose address the chat was given loads by itself', {
  skip: !browser && 'Set CHROME_BIN to run the browser regression',
}, async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'nm-chat-pictures-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  await build({
    stdin: {
      resolveDir: plugin,
      contents: [
        "import { createElement as h } from 'react'",
        "import * as l from 'react/jsx-runtime'",
        "import { createRoot } from 'react-dom/client'",
        "import { flushSync } from 'react-dom'",
        "import * as locales from './src/client/locales.ts'",
        "import { ChatNodeReader } from './src/client/ChatHeadings.ts'",
        "import { lendChatPicture } from './src/client/Pictures.tsx'",
        "const dt = {}, Bc = () => ({}), k8 = () => undefined, Lb = (url) => url, Db = ({ src, alt }) => h('img', { src, alt })",
        patched,
        'const translate = (lang) => (key, values = {}) => (locales[lang][key] ?? key).replace(/\\{(\\w+)\\}/g, (_, k) => values[k]);',
        '(' + mount.toString() + ')({ h, createRoot, flushSync, zb, translate, lendChatPicture, ChatNodeReader })',
      ].join('\n'),
    },
    outfile: join(dir, 'fixture.js'), bundle: true, platform: 'browser', jsx: 'automatic',
    define: { 'process.env.NODE_ENV': '"production"' },
    plugins: [{ name: 'host-primitives', setup(b) {
      b.onResolve({ filter: /^@deepseek-ai\/dsh-client-ui-primitives$/ }, () => ({ path: 'ui', namespace: 'host' }))
      b.onLoad({ filter: /.*/, namespace: 'host' }, () => ({ contents: "export const Button = 'button', Modal = 'dialog'" }))
    } }],
  })
  const page = join(dir, 'fixture.html')
  writeFileSync(page, '<meta charset="utf-8"><body><div data-conversation-content data-conversation-session="main"><div id="chat"></div></div><script src="fixture.js"></script>')
  const output = execFileSync(browser, [
    '--headless', '--no-sandbox', '--disable-gpu', '--no-first-run', '--disable-dev-shm-usage',
    '--user-data-dir=' + join(dir, 'profile'), '--virtual-time-budget=3000', '--dump-dom', pathToFileURL(page).href,
  ], { encoding: 'utf8', timeout: 30_000, stdio: ['ignore', 'pipe', 'pipe'] })
  const captured = /data-test-result="([^"]+)"/.exec(output)
  assert.ok(captured, `the browser fixture did not finish: ${/data-test-error="([^"]*)"/.exec(output)?.[1] ?? 'no error'}`)
  const r = JSON.parse(decodeURIComponent(captured[1]))
  assert.deepEqual(r.without, ['A cat'], 'without the bundle only the description shows')
  const load = (host) => `Load picture: A cat, from ${host}.invalid`
  assert.deepEqual(r.lent, ['img', 'img', load('page'), load('evil'), load('mail'), load('broken'), load('wrote'), 'A cat', 'A cat'])
  assert.equal(r.pressed, 'img')
  assert.equal(r.focus, 'https://evil.invalid/x?d=secret')
})
