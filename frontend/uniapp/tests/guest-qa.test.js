import test from 'node:test'
import assert from 'node:assert/strict'
import { startGuest, loadGuest, saveGuest, advanceGuest, guestTime } from '../src/lib/guest.js'
import { completeTask, finished, startTask } from '../src/lib/session.js'
import { getGlobal, setGlobal, setAccount, storage } from '../src/lib/storage.js'

test('游客完成最后一次手动确认后，重开和过期页面均不能恢复旧餐', () => {
  const epoch = Date.parse('2026-12-27T12:00:00Z')
  const session = startGuest('real', epoch)
  setGlobal('guest:prepared', ['冬瓜'])
  let previous
  for (let i = 1; i <= 10; i++) {
    const now = guestTime(session, epoch + i * 30000)
    if (i === 5) {
      assert.ok(startTask(session, 's2', now, true))
      advanceGuest(session, now, true)
    }
    const active = Object.keys(session.states).find(id => session.states[id].status === 'running')
    assert.ok(active)
    previous = loadGuest()
    assert.ok(completeTask(session, active, now, false))
    advanceGuest(session, now, true)
  }
  assert.ok(finished(session))
  assert.equal(loadGuest(), null)
  assert.equal(getGlobal('guest:prepared'), null)
  saveGuest(previous)
  assert.equal(loadGuest(), null)
})

test('游客放弃与再来一次均不改两个账号的选菜、计时和备料', () => {
  const accounts = ['guest-qa-a', 'guest-qa-b']
  try {
    for (const id of accounts) {
      setAccount(id)
      storage.set('active_session', { id, started: 11 })
      storage.set('selected_recipe_ids', [id])
      storage.set('prepared:meal', [id])
    }
    setAccount(null)
    const old = startGuest('real')
    setGlobal('guest:prepared', ['盐'])
    old.status = 'exited'
    saveGuest(old)
    assert.equal(loadGuest(), null)
    assert.equal(getGlobal('guest:prepared'), null)
    const next = startGuest('demo')
    assert.notEqual(next.id, old.id)
    saveGuest(old)
    assert.equal(loadGuest().id, next.id)
    for (const id of accounts) {
      setAccount(id)
      assert.deepEqual(storage.get('active_session'), { id, started: 11 })
      assert.deepEqual(storage.get('selected_recipe_ids'), [id])
      assert.deepEqual(storage.get('prepared:meal'), [id])
    }
    next.status = 'exited'
    saveGuest(next)
  } finally { setAccount(null) }
})
