// German is complete, keeps every {hole} and says du. The type holds the keys together; what a type
// cannot see is checked here.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { de, en, ja, zh } from '../src/client/locales.ts'
import { CATALOGUE } from '../src/connectors-catalogue.ts'
import { introLines } from '../src/firstrun.ts'
import { harnessGerman } from '../src/client/harness-de.ts'
import { num } from '../src/client/numbers.ts'

const holes = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join()

test('every language has every string, none empty, with the same holes', () => {
  for (const dict of [de, zh, ja]) assert.deepEqual(Object.keys(dict).sort(), Object.keys(en).sort())
  assert.deepEqual(Object.keys(en).filter((k) => holes(de[k]) !== holes(en[k])), [])
  assert.deepEqual(Object.keys(en).filter((k) => en[k].trim() && !de[k].trim()), [])
  assert.equal(de.langTag, 'de')
})

test('German says du', () => {
  assert.deepEqual(Object.values(de).filter((s) => /(?<![.:?„] )(?<!^)\b(Sie|Ihnen|Ihrer?|Ihrem)\b/.test(s)), [])
  assert.match(introLines('de-DE')[2], /dich nennen/)
})

test('the catalogues have a German line for every entry', () => {
  assert.deepEqual(CATALOGUE.filter((c) => !c.about.de).map((c) => c.id), [])
  const { providers } = JSON.parse(readFileSync(new URL('../assets/providers.json', import.meta.url), 'utf8'))
  assert.deepEqual(providers.filter((p) => !p.note_de).map((p) => p.id), [])
})

test('numbers follow the language of the page', () => {
  globalThis.document = { documentElement: { lang: 'de' } }
  try { assert.equal(num(1234.5, 2), '1234,50') } finally { delete globalThis.document }
  assert.equal(num(1234.5, 2), '1234.50')
})

test("the harness's own message box and shared words are German, key for key", () => {
  for (const [ns, pkg] of [['conversation', 'dsh-client-ui-conversation'], ['common', 'dsh-client-locale']]) {
    const source = readFileSync(new URL(`../node_modules/@deepseek-ai/${pkg}/lib/client.js`, import.meta.url), 'utf8')
    // the English table is the one that holds a word only it can hold
    const tables = [...source.matchAll(/const \w+(?:\$\d+)? = \{\n((?:\s+"[\w.-]+": .*\n)+)\s*\};/g)].map((m) => m[1])
    const english = tables.find((t) => t.includes(ns === 'common' ? '"cancel": "Cancel"' : '"input.commands": "Add files'))
    assert.ok(english, `${pkg}: English table not found`)
    const keys = [...english.matchAll(/^\s+"([\w.-]+)": (.*?),?$/gm)]
    assert.deepEqual(keys.filter(([, k]) => harnessGerman[ns][k] === undefined).map(([, k]) => k), [])
    assert.deepEqual(keys.filter(([, k, v]) => v.startsWith('"') && holes(harnessGerman[ns][k]) !== holes(v)).map(([, k]) => k), [])
  }
})
