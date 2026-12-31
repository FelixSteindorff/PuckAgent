import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import { VERSION } from '../lib/cloud.js'

const read = (path) => readFile(new URL(path, import.meta.url), 'utf8')

test('the desktop and the web app judge versions by the same rules', async () => {
  assert.equal(await read('../src/versions.ts'), await read('../../../web/src/versions.ts'))
})

test('the hub is told version and build, from the one source', async () => {
  const release = JSON.parse(await read('../../../nanomuse/version.json'))
  assert.equal(VERSION, `dsh-nanomuse ${release.version}+${release.build}`)
})
