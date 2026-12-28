import { resourceNames } from '../utils.js'

export function toolsFor(recipe, task) {
  const tools = { ...task.resources }
  for (const hold of recipe.holds || []) {
    if (hold.start_task === task.id || hold.end_task === task.id) {
      tools[hold.resource] = (tools[hold.resource] || 0) + (hold.quantity || 1)
    }
  }
  return tools
}

export function toolSummary(recipe, task) {
  return Object.entries(toolsFor(recipe, task))
    .map(([key, count]) => (resourceNames[key] || key) + (count > 1 ? ' × ' + count : '')).join('、') || '无需额外厨具'
}

export function reviewSteps(recipe, capacities) {
  const issues = {}
  const deps = new Map(recipe.tasks.map(t => [t.id, new Set(t.dependencies)]))
  const invalid = (id, message) => { issues[id] = { message, blocking: true } }
  for (const group of recipe.continuous_groups || []) {
    const ids = group.task_ids
    for (const [i, id] of ids.entries()) {
      if (!deps.has(id)) { invalid(recipe.tasks[0].id, '连续步骤引用不存在。'); continue }
      if (i) deps.get(id).add(ids[i - 1])
      for (const dep of deps.get(id)) if (!ids.includes(dep)) deps.get(ids[0])?.add(dep)
    }
  }
  const visited = new Set()
  function visit(id, path) {
    if (visited.has(id)) return
    if (path.has(id)) {
      for (const key of path) invalid(key, '步骤存在循环依赖，请检查前置步骤。')
      return
    }
    path.add(id)
    for (const dep of deps.get(id)) {
      if (!deps.has(dep)) invalid(id, '引用了不存在的前置步骤。')
      else visit(dep, path)
    }
    path.delete(id)
    visited.add(id)
  }
  for (const task of recipe.tasks) {
    visit(task.id, new Set())
    const seconds = Number(task.duration_seconds)
    if (!Number.isInteger(seconds) || seconds <= 0 || seconds > 86400) invalid(task.id, '请填写 1 秒至 24 小时的时长。')
    if (!task.name?.trim()) invalid(task.id, '请填写操作名称。')
    for (const [key, count] of Object.entries(toolsFor(recipe, task))) {
      if (!Number.isInteger(count) || count <= 0) invalid(task.id, '厨具数量必须为正整数。')
      if (capacities && !issues[task.id] && count > (capacities[key] || 0)) {
        issues[task.id] = { message: (resourceNames[key] || key) + '不足，请检查厨具或调整厨房后再排程。', blocking: false }
      }
    }
  }
  return issues
}
