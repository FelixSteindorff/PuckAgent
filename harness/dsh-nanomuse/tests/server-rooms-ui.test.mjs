// The server's rooms in the client: which buttons a row has, how the library searches, which
// built-in ideas come first, and when a post counts as saved.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import vm from 'node:vm'
import { transformSync } from 'esbuild'

const { code } = transformSync(readFileSync(new URL('../src/client/ServerRooms.tsx', import.meta.url), 'utf8'), { loader: 'tsx', format: 'cjs' })
const module = {}
vm.runInThisContext(`(function (require, module) { ${code}\n})`)(() => ({}), module)
const ui = module.exports

const row = (over) => ({ id: 'x', kind: 'chat', title: 'T', detail: '', purpose: '', goalId: '', goal: '', at: '', state: 'done', thread: '', threadTitle: '', chat: '', sensitive: false, routineId: '', repeat: '', ...over })
const labels = (over) => ui.taskActions(row(over), { chat: async () => {}, goal: () => {} }).map((a) => a.label)

test('each kind of row offers what the other devices offer', () => {
  assert.deepEqual(labels({ kind: 'approval', state: 'waiting', thread: 'main', chat: 'main' }), ['srAllow', 'srDecline', 'srOpenChat'])
  assert.deepEqual(labels({ kind: 'question', state: 'waiting', thread: 'main', chat: 'main' }), ['srAnswer'])
  assert.deepEqual(labels({ state: 'running', thread: 'main', chat: 'main' }), ['srStop', 'srOpenChat'])
  assert.deepEqual(labels({ state: 'elsewhere', thread: 'main', chat: 'main' }), ['srOpenChat'], 'another device is at it')
  assert.deepEqual(labels({ kind: 'routine', state: 'planned', routineId: 'r', repeat: 'daily 09:00' }), ['srRunNow', 'planPause'])
  assert.deepEqual(labels({ kind: 'reminder', state: 'paused', routineId: 'r' }), ['planResume', 'srDelete'])
  assert.deepEqual(labels({ kind: 'step', state: 'planned', goalId: 'g' }), ['planWorkNow', 'srShowGoal'])
  assert.deepEqual(labels({ state: 'done', thread: 'hidden' }), [], 'a chat that is not synced has no way in')
})

test('a search goes through every shelf', () => {
  const file = (path, kind, over) => ({ path, name: path.split('/').pop(), kind, size: 1, modified: '', starred: false, threadTitle: '', chat: '', ...over })
  const files = [file('out/trains.md', 'artifact'), file('media/a.png', 'media', { threadTitle: 'Night trains' }), file('b.html', 'space', { starred: true })]
  assert.deepEqual(ui.shelfFiles(files, 'artifact', '').length, 1)
  assert.deepEqual(ui.shelfFiles(files, 'starred', '').map((f) => f.path), ['b.html'])
  assert.deepEqual(ui.shelfFiles(files, 'space', ' Trains ').map((f) => f.kind), ['artifact', 'media'])
})

test('the first ideas come from every section, a post is known by its words', () => {
  const ideas = ['a1', 'a2', 'a3', 'b1', 'c1', 'c2'].map((id) => ({ id, group: id[0] }))
  assert.deepEqual(ui.fewIdeas(ideas, 4).map((i) => i.id), ['a1', 'b1', 'c1', 'a2'])
  const rooms = { posts: [{ id: 'p', title: 'One', body: 'Text' }] }
  assert.equal(ui.savedPost(rooms, { title: 'One ', body: 'Text\n' }).id, 'p')
  assert.equal(ui.savedPost(rooms, { title: 'One', body: 'Other' }), undefined)
  assert.equal(ui.savedPost(undefined, { title: 'One', body: 'Text' }), undefined)
})
