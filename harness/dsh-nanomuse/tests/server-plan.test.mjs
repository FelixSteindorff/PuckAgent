import assert from 'node:assert/strict'
import { test } from 'node:test'
import { outgoingText, parseServerPlan, sendsInTheirName } from '../lib/server-plan.js'
import { privateHttp } from '../lib/connectors.js'

test('the plan document is read defensively', () => {
  const plan = parseServerPlan(JSON.stringify({ goals: [{ id: 'g1', title: 'Read', progress: '0/1', next: 'Pick' }, { title: '' }, 3], routines: [{ id: 'r1', text: 'Look back', repeat: 'daily 18:00', next_at: '2026-12-29T17:00:00Z' }] }))
  assert.equal(plan.goals.length, 1)
  assert.equal(plan.goals[0].next, 'Pick')
  assert.equal(plan.routines[0].nextAt, '2026-12-29T17:00:00Z')
  assert.equal(parseServerPlan('{"goals":[],"routines":[]}').present, true, 'an empty plan still means a server writes the Feed')
  for (const bad of ['', '{', '[]', 'null', '{"goals":5}']) assert.deepEqual(parseServerPlan(bad), { goals: [], routines: [] })
})

test('waiting goals and interests come along, an older server has neither', () => {
  const plan = parseServerPlan(JSON.stringify({ goals: [{ id: 'g1', title: 'Refund', waiting_for: 'a reply', recheck: '2027-01-02', done_when: 'Money is back' }], interests: [{ id: 'm1', topic: 'Night trains', level: 9, chosen: true }, { topic: '' }] }))
  const { waitingFor, recheck, doneWhen } = plan.goals[0]
  assert.deepEqual({ waitingFor, recheck, doneWhen }, { waitingFor: 'a reply', recheck: '2027-01-02', doneWhen: 'Money is back' })
  assert.deepEqual(plan.interests, [{ id: 'm1', topic: 'Night trains', level: 5, chosen: true }])
  assert.equal(parseServerPlan('{"goals":[{"title":"x"}]}').interests, undefined)
})

test('a connector tool that sends is asked about, a draft is not', () => {
  for (const name of ['mcp__quellen__mail_senden', 'mcp__gmail__send_email', 'mcp__x__send']) assert.ok(sendsInTheirName(name), name)
  for (const name of ['mcp__quellen__mail_entwurf', 'mcp__quellen__mail_liste', 'mcp__nanomuse__send', 'bash', 'mcp__x__sender_list']) assert.ok(!sendsInTheirName(name), name)
  assert.equal(outgoingText({ an: 'a@b.c', cc: '', text: 'Hallo' }), 'an: a@b.c\ntext: Hallo')
})

test('at a service signed in to, all but reading is asked about', () => {
  for (const name of ['mcp__github__create_issue', 'mcp__github__get_or_create_page', 'mcp__github-2__add_comment', 'mcp__github__mystery']) assert.ok(sendsInTheirName(name), name)
  for (const name of ['mcp__github__list_issues', 'mcp__notion__notion-get-comments', 'mcp__opentodo__create_task']) assert.ok(!sendsInTheirName(name), name)
})

test('plain http only inside the home network', () => {
  for (const url of ['http://192.168.1.20:8791/mcp', 'http://10.0.0.1/', 'http://172.20.1.1/']) assert.ok(privateHttp(url), url)
  for (const url of ['http://example.com/', 'http://8.8.8.8/', 'http://172.32.0.1/', 'http://192.168.1.1.evil.com/', 'https://10.0.0.1/', 'x']) assert.ok(!privateHttp(url), url)
})

test('goals made here move to the server once, and the agent changes them there', async () => {
  const { default: Rooms } = await import('../lib/rooms.js')
  const sent = []
  const plan = { writable: true, goals: [], routines: [] }
  const cloud = {
    changePlan: async (change) => {
      if (change.title === 'Stuck') throw new Error('offline')
      sent.push(change)
      if (change.op === 'goal_new') plan.goals.push({ id: `g_${sent.length}`, title: change.title, status: 'active', steps: [{ index: 1, title: 'Shoes', status: 'done' }] })
      return { id: 'g_1', plan }
    },
  }
  const rooms = Object.create(Rooms.prototype)
  const goal = (id, title, status) => ({ id, title, status, description: 'why', category: 'hobbies', sessionId: `s-${id}`, summary: 'so far', steps: ['Shoes'], activity: [], due: '2027-03-01' })
  Object.assign(rooms, {
    ctx: { nanomuseCloud: cloud, get: () => undefined }, store: { goals: [goal('a', 'Run', 'tracking'), goal('b', 'Old', 'done'), goal('c', 'Stuck', 'paused')], feed: { posts: [], routine: { elsewhere: true } } },
    serverPlan: { goals: [], routines: [] }, handingOver: false, automations: {}, goalBySession: new Map(), save: async () => {}, broadcast: () => {}, warn: () => {},
  })
  rooms.applyRemotePlan(JSON.stringify(plan))
  await new Promise((done) => setTimeout(done, 20))
  assert.deepEqual(rooms.store.goals.map((g) => g.id), ['b', 'c'], 'a finished goal stays, so does one the server did not take')
  const { op, category, check_in, due, note } = sent[0]
  assert.deepEqual({ op, category, check_in, due, note }, { op: 'goal_new', category: 'creative', check_in: 'daily 09:00', due: '2027-03-01', note: 'so far' })
  assert.deepEqual(rooms.serverGoals[0].steps, [{ index: 1, title: 'Shoes', done: true }])

  const changed = await rooms.updateGoal('run', { summary: 'Ran 3 km', status: 'done' })
  assert.deepEqual(changed, { id: 'g_1', title: 'Run', status: 'done' })
  assert.deepEqual(sent.at(-1), { op: 'goal_change', id: 'g_1', note: 'Ran 3 km', status: 'done' })
  await assert.rejects(rooms.updateGoal('nothing like it', { title: 'x' }))

  // an older server only shows its plan: nothing moves
  rooms.serverPlan = parseServerPlan('{"goals":[],"routines":[]}')
  const before = sent.length
  rooms.applyRemotePlan('{"goals":[],"routines":[]}')
  await new Promise((done) => setTimeout(done, 5))
  assert.equal(sent.length, before)
})

const ANSWER = {
  stamp: 's2',
  tasks: { waiting: [{ id: 'card_1', kind: 'approval', title: 'Send the mail', detail: 'to the landlord', state: 'waiting', thread: 'main', chat: 'main', risk: 'sensitive' }, { title: 'no id' }], done: 5 },
  ideas: { ideas: [{ id: 'idea_1', title: 'Compare trains', kind: 'chat' }, { id: 'x' }], answered: ['cat:a', 3] },
  triggers: { items: [{ id: 't1', kind: 'event', match: 'review', text: 'Brief me', lead_minutes: 30, title: 'Briefing', status: 'paused' }, { id: 't2', kind: 'watch', text: 'x' }], available: { mail: true, watch: false } },
  posts: [{ id: 'post_1', title: 'Night trains', body: 'More of them' }],
}

test('the server rooms are read defensively', async () => {
  const { inOrder, parseServerFiles, parseServerRooms } = await import('../lib/server-rooms.js')
  assert.deepEqual(parseServerPlan('{"goals":[],"rooms":{"stamp":"s1","waiting":2}}').rooms, { stamp: 's1', waiting: 2 })
  assert.equal(parseServerPlan('{"goals":[]}').rooms, undefined, 'an older server')
  const rooms = parseServerRooms(ANSWER)
  assert.deepEqual(rooms.tasks.waiting.map((t) => [t.id, t.chat, t.sensitive]), [['card_1', 'main', true]])
  assert.deepEqual([rooms.tasks.running, rooms.tasks.done], [[], []])
  assert.deepEqual([rooms.ideas.items.length, rooms.ideas.answered], [1, ['cat:a']])
  assert.equal(rooms.triggers.items[0].leadMinutes, 30)
  assert.deepEqual(rooms.triggers.items.map((i) => [i.title, i.paused]), [['Briefing', true], ['', false]], 'an older server names none and pauses none')
  assert.deepEqual(inOrder([{ id: 'r1', paused: true }, { id: 'r2', paused: false }], rooms.triggers.items).map((i) => i.id), ['r2', 't2', 'r1', 't1'])
  for (const bad of [null, 3, 'x', { tasks: [], ideas: 1, triggers: null, posts: {} }]) assert.deepEqual(parseServerRooms(bad).tasks.waiting, [])
  assert.deepEqual(parseServerFiles({ files: [{ path: 'a/b.md', name: 'b.md', size: 3, kind: 'artifact', starred: true }, {}] }).map((f) => [f.path, f.starred]), [['a/b.md', true]])
})

test('the rooms are read when the stamp moves, and forgotten with the account', async () => {
  const { default: Rooms } = await import('../lib/rooms.js')
  let asked = 0
  let shown = 0
  const rooms = Object.create(Rooms.prototype)
  Object.assign(rooms, {
    ctx: { nanomuseCloud: { serverRooms: async () => { asked++; return ANSWER } }, get: () => undefined }, store: { goals: [], feed: { posts: [], routine: { elsewhere: true } } },
    serverPlan: { goals: [], routines: [] }, save: async () => {}, broadcast: () => { shown++ }, warn: () => {},
  })
  const plan = (stamp) => { rooms.applyRemotePlan(JSON.stringify({ goals: [], routines: [], ...(stamp ? { rooms: { stamp, waiting: 1 } } : {}) })); return new Promise((done) => setTimeout(done, 10)) }
  await plan('s2')
  await plan('s2')
  assert.equal(asked, 1, 'the same stamp asks nothing')
  assert.equal(rooms.serverRooms.tasks.waiting.length, 1)
  await plan('s3')
  assert.equal(asked, 2)
  await plan('')
  assert.equal(rooms.serverRooms, undefined)
  assert.ok(shown > 2)
})

test('the plan names how often Puck asks, for every device', () => {
  assert.equal(parseServerPlan('{"goals":[],"safety_level":"independent"}').safetyLevel, 'independent')
  assert.equal(parseServerPlan('{"goals":[],"safety_level":"unattended"}').safetyLevel, undefined)
  assert.equal(parseServerPlan('{"goals":[]}').safetyLevel, undefined)
})
