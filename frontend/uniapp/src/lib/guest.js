import sample from './sample-meal.json' with { type: 'json' }
import { getGlobal, setGlobal, removeGlobal } from './storage.js'
import { createSession, deadline, elapsed, finished, readyToStart, startTask, completeTask, hasCountdown, upcoming, dueAlerts } from './session.js'
import { uid } from '../utils.js'

const key = 'guest:session'
const clone = value => JSON.parse(JSON.stringify(value))

export function loadGuest() {
  const session = getGlobal(key)
  return session?.snapshot?.template === sample.template && ['demo', 'real'].includes(session.mode) &&
    session.status !== 'exited' && !finished(session) ? clone(session) : null
}

export function saveGuest(session) {
  if (getGlobal(key)?.id !== session.id) return
  if (session.status === 'exited' || finished(session)) {
    removeGlobal(key)
    removeGlobal('guest:prepared')
  } else {
    setGlobal(key, clone(session))
  }
}

export function guestTime(session, now = Date.now()) {
  const start = Date.parse(session.started_at)
  return new Date(start + (Number(now) - start) * (session.mode === 'demo' ? 24 : 1))
}

export function startGuest(mode, now = Date.now()) {
  if (!['demo', 'real'].includes(mode)) throw new Error('请选择体验方式。')
  const session = { ...createSession(sample, uid(), now), mode }
  startAvailable(session, new Date(now))
  setGlobal(key, clone(session))
  return session
}

function running(session) {
  return session.snapshot.request.tasks.filter(task => session.states[task.id]?.status === 'running')
}

function startAvailable(session, time, simulate = false) {
  let changed = false
  for (const row of upcoming(session)) {
    if (!readyToStart(session, row.task_id, time, true)) continue
    const task = session.snapshot.request.tasks.find(item => item.id === row.task_id)
    if (!simulate && session.mode === 'real' && hasCountdown(task)) break
    changed = startTask(session, row.task_id, time, true) || changed
  }
  return changed
}

// Project the fixed sample at completion boundaries. Only the copy releases
// resources at estimated deadlines. Real cooking still requires confirmation.
export function replanGuest(session, time) {
  const copy = clone(session)
  copy.paused = false
  let cursor = elapsed(copy, time)
  while (!finished(copy)) {
    const at = new Date(Date.parse(copy.origin) + cursor * 1000)
    startAvailable(copy, at, true)
    const active = running(copy)
    if (!active.length) return false
    cursor = Math.max(cursor + 1, Math.min(...active.map(task => deadline(copy, task))))
    for (const task of active) {
      if (deadline(copy, task) <= cursor) {
        completeTask(copy, task.id, new Date(Date.parse(copy.origin) + cursor * 1000), false)
      }
    }
  }
  for (const row of session.snapshot.plan.tasks) {
    const state = copy.states[row.task_id]
    row.start_seconds = state.started
    row.end_seconds = state.ended
  }
  session.needs_replan = false
  return true
}

export function advanceGuest(session, time, force = false) {
  const alerts = dueAlerts(session, time)
  let changed = force || alerts.length > 0
  if (!session.paused && session.mode === 'demo') {
    for (const task of running(session)) {
      if (deadline(session, task) <= elapsed(session, time)) {
        completeTask(session, task.id, time, false)
        changed = true
      }
    }
  }
  if (!session.paused && startAvailable(session, time)) changed = true
  if (changed) {
    if (!finished(session)) replanGuest(session, time)
    saveGuest(session)
  }
  return alerts
}
