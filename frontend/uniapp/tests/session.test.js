import test from 'node:test'
import assert from 'node:assert/strict'
import { createSession, tick, startTask, completeTask, executionStatus } from '../src/lib/session.js'

const at = seconds => new Date(1700000000000 + seconds * 1000)
function make({ passive = true, timed = false } = {}) {
  const tasks = [
    { id: 'prep', recipe_id: 'r', duration_seconds: 10, attention_type: 'active', resources: {}, dependencies: [] },
    { id: 'next', recipe_id: 'r', duration_seconds: 30, attention_type: passive ? 'passive' : 'active', resources: {}, dependencies: ['prep'] },
  ]
  return createSession({ origin: at(0).toISOString(), request: { tasks, holds: [], cook_count: 1, capacities: {}, target_finish_seconds: timed ? 300 : null },
    plan: { tasks: [{ task_id: 'prep', start_seconds: 0 }, { task_id: 'next', start_seconds: 100 }] } }, 'test', at(0))
}
function prepDone(session) {
  startTask(session, 'prep', at(0))
  completeTask(session, 'prep', at(10))
}

test('pending passive step shows a manual start prompt and never auto-starts', () => {
  const session = make()
  prepDone(session)
  assert.equal(session.resting, false)
  assert.equal(executionStatus(session, at(10)).kind, 'manual_start')
  tick(session, at(200))
  assert.equal(session.states.next, undefined)
  assert.equal(startTask(session, 'next', at(200)), true)
  assert.equal(session.states.next.started, 200)
  assert.equal(executionStatus(session, at(200)).kind, 'background')
})

test('timed human step starts when due instead of becoming stuck at rest', () => {
  const session = make({ passive: false, timed: true })
  prepDone(session)
  assert.equal(executionStatus(session, at(10)).kind, 'waiting_time')
  session.resting = true // Simulate a saved session from the broken version.
  tick(session, at(99))
  assert.equal(session.resting, false)
  assert.equal(session.states.next, undefined)
  tick(session, at(100))
  assert.equal(session.states.next.status, 'running')
  assert.equal(executionStatus(session, at(100)).kind, 'running')
})

test('old saved rest flag is cleared, but a real pause is preserved', () => {
  const session = make({ passive: false, timed: true })
  prepDone(session)
  session.resting = true
  session.paused = true
  assert.equal(tick(session, at(200)), true)
  assert.equal(session.resting, false)
  assert.equal(session.states.next, undefined)
  assert.equal(executionStatus(session, at(200)).kind, 'paused')
  session.paused = false
  tick(session, at(200))
  assert.equal(session.states.next.status, 'running')
})

test('background completion releases a dependent human task without a continue click', () => {
  const session = make()
  session.snapshot.request.tasks[1].resources = { oven: 1 }
  session.snapshot.request.capacities = { oven: 1 }
  session.snapshot.request.tasks.push({ id: 'serve', recipe_id: 'r', attention_type: 'active', duration_seconds: 10, resources: {}, dependencies: ['next'] })
  session.snapshot.plan.tasks.push({ task_id: 'serve', start_seconds: 200 })
  prepDone(session)
  startTask(session, 'next', at(100))
  assert.equal(executionStatus(session, at(150)).kind, 'background')
  tick(session, at(190))
  assert.equal(session.states.next.status, 'completed')
  assert.equal(session.states.serve.status, 'running')
  completeTask(session, 'serve', at(200))
  assert.equal(executionStatus(session, at(200)).kind, 'completed')
})

test('blocked tasks distinguish missing dependencies from occupied equipment', () => {
  const session = make()
  session.snapshot.plan.tasks = [{ task_id: 'next', start_seconds: 100 }]
  assert.equal(executionStatus(session, at(100)).title, '等待前置步骤完成')
  session.states.prep = { status: 'completed', started: 0, ended: 10 }
  session.snapshot.request.tasks[1].resources = { oven: 1 }
  assert.equal(executionStatus(session, at(100)).title, '等待设备可用')
})

test('due background steps are offered before auto-starting prep', async () => {
  const { upcoming } = await import('../src/lib/session.js')
  const session = make()
  const request = session.snapshot.request
  request.tasks.push(...['soak', 'rice'].map(id => ({ id, duration_seconds: 1800, attention_type: 'passive', resources: {}, dependencies: [] })))
  session.snapshot.plan.tasks.push(...['soak', 'rice'].map(task_id => ({ task_id, start_seconds: 0 })))
  assert.deepEqual(upcoming(session).slice(0, 2).map(t => t.task_id), ['soak', 'rice'])
  tick(session, at(0))
  assert.equal(session.states.prep, undefined)
  assert.equal(executionStatus(session, at(0)).kind, 'manual_start')
  startTask(session, 'soak', at(1))
  tick(session, at(1))
  assert.equal(session.states.prep, undefined)
  startTask(session, 'rice', at(2))
  tick(session, at(2))
  assert.equal(session.states.prep.status, 'running')
})

test('future or resource-blocked background steps do not block prep', () => {
  for (const blocked of [false, true]) {
    const session = make()
    session.snapshot.request.tasks.push({ id: 'soak', duration_seconds: 100, attention_type: 'passive', resources: blocked ? { bowl: 1 } : {}, dependencies: [] })
    session.snapshot.plan.tasks.push({ task_id: 'soak', start_seconds: blocked ? 0 : 100 })
    tick(session, at(0))
    assert.equal(session.states.prep.status, 'running')
  }
})
