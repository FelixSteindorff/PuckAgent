import assert from 'node:assert/strict'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { FeedSync } from '../lib/feed-sync.js'
import { RelayError } from '../lib/relay.js'

/** A relay with one account, as `cloud/nanomuse_cloud/sync.py` answers. */
function fakeRelay() {
  const rows = new Map()
  let cursor = 0
  return {
    rows,
    calls: 0,
    async syncFeed(_token, since) {
      this.calls += 1
      return { cursor, more: false, entries: [...rows.values()].filter((row) => row.seq > since).sort((a, b) => a.seq - b.seq) }
    },
    async pushSyncFeed(_token, device, entries) {
      for (const e of entries) {
        if (e.liked !== undefined && !e.kind) {
          const row = rows.get(e.id)
          if (row && !row.deleted && row.liked !== e.liked) rows.set(e.id, { ...row, liked: e.liked, seq: ++cursor })
          continue
        }
        cursor += 1
        rows.set(e.id, e.deleted
          ? { id: e.id, device, deleted: true, seq: cursor }
          : { id: e.id, device, deviceName: `Name of ${device}`, kind: e.kind, title: e.title, text: e.text, area: e.area, quiet: false, liked: rows.get(e.id)?.liked === true, createdAt: e.created_at, deleted: false, seq: cursor })
      }
    },
  }
}

async function device(t, relay, id, account = { id: 'a1' }) {
  const dir = await mkdtemp(join(tmpdir(), 'nm-feed-'))
  t.after(() => rm(dir, { recursive: true, force: true }))
  const room = {
    posts: [],
    changes: 0,
    sharedPosts() { return this.posts },
    async removeShared(postId) { this.posts = this.posts.filter((p) => p.id !== postId) },
    async likeShared(postId, on) { this.posts.find((p) => p.id === postId).liked = on },
    remoteFeedChanged() { this.changes += 1 },
  }
  const make = () => new FeedSync(relay, () => room, () => id, async () => 'tok', () => account.id, () => join(dir, 'feed-sync.json'))
  return { room, make, sync: make(), account }
}

const post = (id, title = 'Title') => ({ id, at: Date.now(), title, body: 'Body', area: 'news' })

test('off by default: nothing is sent and nothing is asked', async (t) => {
  const relay = fakeRelay()
  const desk = await device(t, relay, 'Desk-1')
  desk.room.posts = [post('post_1')]
  await desk.sync.sync()
  assert.equal(relay.calls, 0)
  assert.equal(relay.rows.size, 0)
})

test('a post shows on the other device once, survives a restart, and goes everywhere when removed there', async (t) => {
  const relay = fakeRelay()
  const desk = await device(t, relay, 'Desk-1')
  const phone = await device(t, relay, 'phone-1')
  await desk.sync.setEnabled(true)
  await phone.sync.setEnabled(true)
  desk.room.posts = [post('post_1', 'Found it')]
  await desk.sync.sync()
  assert.deepEqual([...relay.rows.keys()], ['desk-1:post_1'])
  await phone.sync.sync()
  assert.deepEqual(phone.sync.posts().map((p) => [p.title, p.device]), [['Found it', 'Name of Desk-1']])
  assert.deepEqual(desk.sync.posts(), [])

  const again = phone.make()
  await again.load()
  assert.equal(again.posts().length, 1)

  await again.delete('desk-1:post_1')
  await again.sync()
  assert.deepEqual(again.posts(), [])
  await desk.sync.sync()
  assert.deepEqual(desk.room.posts, [])
  assert.equal(relay.rows.get('desk-1:post_1').deleted, true)
})

test('a like reaches the device that wrote the post, and its own like reaches the others', async (t) => {
  const relay = fakeRelay()
  const desk = await device(t, relay, 'Desk-1')
  const phone = await device(t, relay, 'phone-1')
  await desk.sync.setEnabled(true)
  await phone.sync.setEnabled(true)
  desk.room.posts = [post('post_1')]
  // liked before the relay has the post: the like follows it
  desk.room.posts[0].liked = true
  await desk.sync.likedLocal('post_1', true)
  await desk.sync.sync()
  await phone.sync.sync()
  assert.equal(phone.sync.posts()[0].liked, true)
  await desk.sync.sync()
  assert.equal(desk.room.posts[0].liked, true)
  await phone.sync.like('desk-1:post_1', false)
  assert.equal(phone.sync.posts()[0].liked, false)
  await phone.sync.sync()
  await desk.sync.sync()
  assert.equal(desk.room.posts[0].liked, false)
  await assert.rejects(phone.sync.like('nope', true), { status: 404 })
})

test('removing an own post removes it on the other device', async (t) => {
  const relay = fakeRelay()
  const desk = await device(t, relay, 'desk-1')
  const phone = await device(t, relay, 'phone-1')
  await desk.sync.setEnabled(true)
  await phone.sync.setEnabled(true)
  desk.room.posts = [post('post_1')]
  await desk.sync.sync()
  await phone.sync.sync()
  desk.room.posts = []
  await desk.sync.deletedLocal('post_1')
  await desk.sync.sync()
  await phone.sync.sync()
  assert.deepEqual(phone.sync.posts(), [])
})

test('another account never sees the entries kept here', async (t) => {
  const relay = fakeRelay()
  const desk = await device(t, relay, 'desk-1')
  await desk.sync.setEnabled(true)
  await relay.pushSyncFeed('tok', 'phone-1', [{ id: 'phone-1:x', kind: 'run', title: 'Private', text: '', created_at: 1 }])
  await desk.sync.sync()
  assert.equal(desk.sync.posts().length, 1)
  desk.account.id = 'a2'
  assert.deepEqual(desk.sync.posts(), [])
})

test('an older relay is asked once per connection', async (t) => {
  let calls = 0
  const relay = { async syncFeed() { calls += 1; throw new RelayError(404, 'not_found', 'Not Found') }, async pushSyncFeed() {} }
  const desk = await device(t, relay, 'desk-1')
  await desk.sync.setEnabled(true)
  await desk.sync.sync()
  await desk.sync.sync()
  assert.equal(calls, 1)
})
