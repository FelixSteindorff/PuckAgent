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
