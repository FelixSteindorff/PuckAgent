// The page Models: the web app and this plugin draw it from the same two files.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

test('the page and its words are the same file as in the web app', () => {
  for (const name of ['page.ts', 'words.ts']) {
    const ours = readFileSync(new URL(`../src/client/models-page/${name}`, import.meta.url), 'utf8')
    const web = readFileSync(new URL(`../../../web/src/models-page/${name}`, import.meta.url), 'utf8')
    assert.ok(ours === web, `src/client/models-page/${name} must be web/src/models-page/${name} (copy it over)`)
  }
})
