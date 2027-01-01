#!/usr/bin/env node
// Writes the connectors catalogue (scripts/connectors-catalogue.ts) as JSON for those who
// read it: the server (nanomuse/connectors.py) from its package, the Android app from its
// assets. The web app and the other apps ask the server.
// Run after editing the catalogue:
//
//   node scripts/connectors-json.mjs          # write
//   node scripts/connectors-json.mjs --check  # exit 1 when the JSON is stale (CI)
//
// Needs Node 22.6+ (type stripping); the catalogue file is types and data only.
import { readFileSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = resolve(root, 'scripts/connectors-catalogue.ts')
const phones = [
  resolve(root, 'android/src/android/app/src/main/assets/nanomuse/connectors.json'),
]

const { BUILT_IN, CATALOGUE, CATEGORY_ORDER, SELF_HOSTED } = await import(pathToFileURL(source).href)
const unspoken = [...CATALOGUE, ...SELF_HOSTED, ...BUILT_IN].filter((row) => row.about && !['en', 'zh', 'de'].every((lang) => row.about[lang]))
if (unspoken.length) {
  console.error(`no line in English, Chinese and German: ${unspoken.map((row) => row.id).join(', ')}`)
  process.exit(1)
}
// a phone that connects by itself asks without the vendor's extra parameters (`params`) or the
// smaller set of permissions, so what needs them is connected on the server
const onPhones = CATALOGUE.filter((row) => !row.auth.params)
const phone = JSON.stringify({ categories: CATEGORY_ORDER, connectors: onPhones }, null, 2) + '\n'
// the always-on server also reaches what the person hosts themselves, and speaks to some
// services without an MCP server in between
const runtime = JSON.stringify({ categories: CATEGORY_ORDER, connectors: CATALOGUE, selfHosted: SELF_HOSTED, builtIn: BUILT_IN }, null, 2) + '\n'
const targets = [...phones.map((path) => [path, phone]), [resolve(root, 'nanomuse/connectors.json'), runtime]]

let stale = false
for (const [target, json] of targets) {
  if (process.argv.includes('--check')) {
    let current = ''
    try { current = readFileSync(target, 'utf8') } catch { /* missing counts as stale */ }
    if (current !== json) { stale = true; console.error(`stale: ${target}`) }
  } else {
    writeFileSync(target, json)
    console.log(target)
  }
}
if (stale) {
  console.error(`run \`node scripts/connectors-json.mjs\` and commit the result`)
  process.exit(1)
}
