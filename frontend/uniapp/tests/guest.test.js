import test from 'node:test'
import assert from 'node:assert/strict'
import { advanceGuest, guestTime, loadGuest, saveGuest, startGuest } from '../src/lib/guest.js'
import { completeTask, deadline, extendTimer, finished, readyToStart, startTask } from '../src/lib/session.js'
import { getGlobal, setGlobal, setAccount, storage } from '../src/lib/storage.js'

const epoch = Date.parse('2026-12-27T01:00:00Z')

test('24x demonstration cooks in a minute, leaving account and preview selections isolated', () => {
  setAccount('guest-test')
  storage.set('active_session', { id: 'private' })
  setGlobal('guest:prepared', ['egg'])
  const session = startGuest('demo', epoch)
  assert.deepEqual(getGlobal('guest:prepared'), ['egg'])
  for (let i = 0; i <= 60000; i += 500) advanceGuest(session, guestTime(session, epoch + i))
  assert.equal(finished(session), true)
  assert.equal(loadGuest(), null)
  assert.equal(getGlobal('guest:prepared'), null)
  assert.deepEqual(storage.get('active_session'), { id: 'private' })
  setAccount(null)
})

test('real steps require manual confirmation and local projections respect running timers', () => {
  const session = startGuest('real', epoch)
  const at = guestTime(session, epoch + 300000)
  advanceGuest(session, at)
  assert.equal(session.states.s0.status, 'running')
  for (const id of ['s0', 't0', 't1', 's1']) {
    assert.equal(completeTask(session, id, at, false), true)
    advanceGuest(session, at, true)
  }
  assert.equal(session.states.s2, undefined)
  assert.equal(startTask(session, 's2', at, true), true)
  advanceGuest(session, at, true)
  assert.equal(session.states.g0.status, 'running')
  assert.equal(readyToStart(session, 't2', at, true), false)
  const end = () => session.snapshot.plan.tasks.find(row => row.task_id === 's3').start_seconds
  const before = end()
  assert.equal(extendTimer(session, 's2', 3, at), true)
  advanceGuest(session, at, true)
  assert.equal(end(), before + 180)
  session.paused = true
  saveGuest(session)
  const restored = loadGuest()
  const soup = restored.snapshot.request.tasks.find(t => t.id === 's2')
  assert.equal(deadline(restored, soup), 1200)
  const later = new Date(epoch + 1300000)
  assert.equal(advanceGuest(restored, later).length, 1)
  assert.equal(advanceGuest(restored, later).length, 0)
  assert.equal(restored.states.s2.status, 'running')
  assert.equal(restored.states.t2, undefined)
  restored.status = 'exited'
  saveGuest(restored)
  assert.equal(loadGuest(), null)
})

test('paused demo does not advance and stale saves cannot replace a replay', () => {
  const first = startGuest('demo', epoch)
  first.paused = true
  advanceGuest(first, guestTime(first, epoch + 30000), true)
  assert.equal(loadGuest().states.s0.status, 'running')
  const second = startGuest('real', epoch)
  saveGuest(first)
  assert.equal(loadGuest().id, second.id)
})
