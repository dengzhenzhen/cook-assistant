const clone = value => JSON.parse(JSON.stringify(value))
const secondsAt = (session, now) => Math.max(0, Math.floor((new Date(now).getTime() - Date.parse(session.origin)) / 1000))
const tasksOf = session => session.snapshot.request.tasks
const taskOf = (session, id) => tasksOf(session).find(task => task.id === id)
const rowsOf = session => session.snapshot.plan.tasks

export function createSession(snapshot, id, now = new Date()) {
  const first = Math.min(...snapshot.plan.tasks.map(row => row.start_seconds))
  const timed = snapshot.request.target_finish_seconds != null
  return { id, snapshot: clone(snapshot), origin: timed ? snapshot.origin : new Date(new Date(now).getTime() - first * 1000).toISOString(),
    started_at: new Date(now).toISOString(), states: {}, auto_seconds: 60, paused: false, resting: false, clock_version: 2 }
}
export function elapsed(session, now = new Date()) { return secondsAt(session, now) }
export function finished(session) { return tasksOf(session).every(task => session.states[task.id]?.status === 'completed') }
export function upcoming(session) { return rowsOf(session).filter(row => !session.states[row.task_id]).sort((a, b) => a.start_seconds - b.start_seconds ||
    Number(hasCountdown(taskOf(session, b.task_id))) - Number(hasCountdown(taskOf(session, a.task_id)))) }
export function needsWatching(session) {
  return tasksOf(session).some(task => session.states[task.id]?.status === 'running' && (task.attention_type !== 'passive' || task.resources?.burner)) ||
    (session.snapshot.request.holds || []).some(hold => hold.resource === 'burner' && session.states[hold.start_task] && !(hold.end_task && session.states[hold.end_task]?.status === 'completed'))
}
export function automatic(session, task) {
  if (task.attention_type !== 'passive') return false
  const ids = new Set()
  const visit = id => { if (ids.has(id)) return; ids.add(id); (taskOf(session, id)?.dependencies || []).forEach(visit) }
  visit(task.id)
  const resources = new Set(Object.keys(task.resources || {}))
  for (const hold of session.snapshot.request.holds || []) {
    if (ids.has(hold.start_task) && !(hold.end_task && hold.end_task !== task.id && ids.has(hold.end_task))) resources.add(hold.resource)
  }
  return resources.size > 0 && [...resources].every(resource => ['rice_cooker', 'oven', 'microwave', 'air_fryer'].includes(resource))
}
export function hasCountdown(task) { return task.attention_type === 'passive' }
export function canStart(session, candidate) {
  const demand = {}
  const add = (key, count) => { demand[key] = (demand[key] || 0) + count }
  for (const task of tasksOf(session)) {
    if (session.states[task.id]?.status !== 'running' && task.id !== candidate.id) continue
    Object.entries(task.resources || {}).forEach(([key, count]) => add(key, count))
    if (task.attention_type !== 'passive') add('cook', 1)
  }
  for (const hold of session.snapshot.request.holds || []) {
    if ((session.states[hold.start_task] || hold.start_task === candidate.id) && !(hold.end_task && session.states[hold.end_task]?.status === 'completed')) add(hold.resource, hold.quantity || 1)
  }
  const capacities = { ...session.snapshot.request.capacities, cook: session.snapshot.request.cook_count || 1 }
  return Object.entries(demand).every(([key, count]) => count <= (capacities[key] || 0))
}
function dependenciesDone(session, task) {
  const groups = session.snapshot.request.continuous_groups || []
  const group = groups.find(item => item.task_ids.includes(task.id))
  const dependencies = new Set(task.dependencies || [])
  if (group) {
    const index = group.task_ids.indexOf(task.id)
    if (index > 0) dependencies.add(group.task_ids[index - 1])
    else {
      const members = new Set(group.task_ids)
      for (const member of group.task_ids) {
        for (const dependency of taskOf(session, member)?.dependencies || []) {
          if (!members.has(dependency)) dependencies.add(dependency)
        }
      }
    }
  }
  return [...dependencies].every(id => session.states[id]?.status === 'completed')
}
export function readyToStart(session, id, now = new Date(), allowEarly = false) {
  if (session.status === 'exited' || session.paused || session.states[id]) return false
  const row = rowsOf(session).find(row => row.task_id === id)
  const task = taskOf(session, id)
  return Boolean(row && task && (allowEarly || row.start_seconds <= elapsed(session, now)) && dependenciesDone(session, task) && canStart(session, task))
}
export function startTask(session, id, now = new Date(), allowEarly = false) {
  if (!readyToStart(session, id, now, allowEarly)) return false
  session.resting = false
  session.states[id] = { status: 'running', started: elapsed(session, now) }
  return true
}
function pendingBackground(session, now) {
  return upcoming(session).some(row => {
    const task = taskOf(session, row.task_id)
    return task && hasCountdown(task) && readyToStart(session, task.id, now)
  })
}
export function startNext(session, now = new Date()) {
  if (session.status === 'exited' || session.paused || pendingBackground(session, now)) return false
  for (const row of rowsOf(session)) {
    const task = taskOf(session, row.task_id)
    // Passive steps require explicit confirmation that the appliance/pot is on.
    if (!task || hasCountdown(task) || session.states[task.id]) continue
    if (session.snapshot.request.target_finish_seconds != null && elapsed(session, now) < row.start_seconds) continue
    if (dependenciesDone(session, task) && canStart(session, task)) {
      session.resting = false
      session.states[task.id] = { status: 'running', started: elapsed(session, now) }
      return true
    }
  }
  return false
}
export function completeTask(session, id, now = new Date(), advance = true) {
  if (session.status === 'exited') return false
  const state = session.states[id]
  if (!state || state.status !== 'running') return false
  state.status = 'completed'
  state.ended = Math.max(state.started, elapsed(session, now))
  session.resting = false
  if (advance) startNext(session, now)
  return true
}
// Waiting is derived from tasks, not a persistent flag that can block scheduling.
export function executionStatus(session, now = new Date()) {
  if (session.status === 'exited') return { kind: 'exited', title: '已退出' }
  if (finished(session)) return { kind: 'completed', title: '全部完成' }
  if (session.paused) return { kind: 'paused', title: '已暂停', description: '点击“恢复安排新步骤”继续；已启动的后台任务仍会计时。' }
  const tasks = tasksOf(session)
  const running = tasks.filter(task => session.states[task.id]?.status === 'running')
  if (running.some(task => !hasCountdown(task))) return { kind: 'running', title: '按计划进行' }
  const pending = upcoming(session).map(row => taskOf(session, row.task_id)).filter(Boolean)
  const available = pending.filter(task => dependenciesDone(session, task) && canStart(session, task))
  if (available.some(hasCountdown)) return { kind: 'manual_start', title: '等待启动后台步骤', description: '请在“接下来”点击对应步骤的“开始并计时”，实际启动后才开始倒计时。' }
  if (available.some(task => readyToStart(session, task.id, now))) return { kind: 'ready', title: '有步骤可以开始', description: '请在“接下来”选择要开始的步骤。' }
  if (available.length) return { kind: 'waiting_time', title: '等待计划开始时间', description: '到达计划时间后会自动安排人工步骤，也可在“接下来”手动提前开始。' }
  if (running.length) return { kind: 'background', title: '等待后台步骤完成', description: '后台任务正在计时，结束后继续安排；需要手动确认的步骤请长按确认完成。' }
  const dependenciesReady = pending.some(task => dependenciesDone(session, task))
  return { kind: 'blocked', title: dependenciesReady ? '等待设备可用' : '等待前置步骤完成', description: '请检查前置步骤及设备占用情况，必要时重新安排剩余步骤。' }
}
export function tick(session, now = new Date()) {
  if (session.status === 'exited') return false
  const seconds = elapsed(session, now)
  // Migrate saved sessions stuck in the old automatically-entered rest state.
  let changed = Boolean(session.resting)
  session.resting = false
  for (const task of tasksOf(session)) {
    const state = session.states[task.id]
    if (state?.status === 'running' && automatic(session, task) && seconds >= deadline(session, task) + (session.auto_seconds ?? 60)) {
      state.status = 'completed'
      state.ended = deadline(session, task) + (session.auto_seconds ?? 60)
      changed = true
    }
  }
  if (session.paused) return changed
  if (pendingBackground(session, now)) return changed
  if (changed) startNext(session, now)
  for (const row of rowsOf(session)) {
    const task = taskOf(session, row.task_id)
    if (task && !hasCountdown(task) && !session.states[task.id] && seconds >= row.start_seconds && dependenciesDone(session, task) && canStart(session, task)) {
      session.states[task.id] = { status: 'running', started: seconds }
      changed = true
    }
  }
  return changed
}
export function buildReplan(session, now = new Date()) {
  const request = clone(session.snapshot.request)
  request.now_seconds = elapsed(session, now)
  request.execution = Object.entries(session.states).map(([task_id, state]) => ({ task_id, actual_start: state.started,
    actual_end: state.status === 'completed' ? state.ended : null,
    remaining_seconds: state.status === 'running' ? Math.min(86400, Math.max(1, deadline(session, taskOf(session, task_id)) - request.now_seconds)) : null }))
  return request
}
export function applyReplan(session, plan) { session.snapshot.plan = clone(plan); session.needs_replan = false; return session }

export function deadline(session, task) {
  const state = session.states[task.id]
  return state.started + task.duration_seconds + (state.extra_seconds || 0)
}

export function extendTimer(session, id, minutes, now = new Date()) {
  const task = taskOf(session, id)
  const state = session.states[id]
  if (session.status === 'exited' || state?.status !== 'running' || !hasCountdown(task) || ![1, 3].includes(minutes)) return false
  const end = deadline(session, task)
  const current = elapsed(session, now)
  const next = Math.max(end, current) + minutes * 60
  if (next - current > 86400 || (automatic(session, task) && current >= end + (session.auto_seconds ?? 60))) return false
  state.extra_seconds = next - state.started - task.duration_seconds
  session.needs_replan = true
  return true
}

export function dueAlerts(session, now = new Date()) {
  if (session.status === 'exited') return []
  return tasksOf(session).filter(task => {
    const state = session.states[task.id]
    if (state?.status !== 'running' || !hasCountdown(task)) return false
    const end = deadline(session, task)
    if (elapsed(session, now) < end || state.alerted_at === end) return false
    state.alerted_at = end
    return true
  })
}
