import test from 'node:test'
import assert from 'node:assert/strict'
import { createSession, extendTimer, dueAlerts, buildReplan, tick, startTask } from '../src/lib/session.js'

const at = seconds => new Date(seconds * 1000)
function timers() {
  const tasks = ['oven', 'burner'].map(id => ({ id, duration_seconds: 20, attention_type: 'passive', resources: { [id]: 1 } }))
  const s = createSession({ request: { tasks, capacities: { oven: 1, burner: 1 } }, plan: { tasks: tasks.map(t => ({ task_id: t.id, start_seconds: 0 })) } }, 'meal', at(0))
  for (const t of tasks) startTask(s, t.id, at(0))
  return s
}
test('延时跨重启，重排和自动确认使用同一截止时间', () => {
  let s = timers()
  s.paused = true
  assert.ok(extendTimer(s, 'oven', 1, at(10)))
  assert.ok(extendTimer(s, 'oven', 3, at(15)))
  s = JSON.parse(JSON.stringify(s))
  assert.equal(buildReplan(s, at(20)).execution[0].remaining_seconds, 240)
  assert.deepEqual(dueAlerts(s, at(20)).map(t => t.id), ['burner'])
  tick(s, at(319))
  assert.equal(s.states.oven.status, 'running')
  assert.equal(dueAlerts(s, at(319)).length, 1)
  tick(s, at(320))
  assert.equal(s.states.oven.status, 'completed')
  assert.equal(s.states.burner.status, 'running')
  assert.equal(extendTimer(s, 'oven', 1, at(320)), false)
})
test('两锅同时到期只提醒一次，超时延长从当前时刻算', () => {
  const s = timers()
  assert.equal(dueAlerts(s, at(20)).length, 2)
  assert.equal(dueAlerts(s, at(21)).length, 0)
  extendTimer(s, 'burner', 1, at(40))
  assert.equal(dueAlerts(s, at(99)).length, 0)
  assert.equal(dueAlerts(s, at(100)).length, 1)
})

import { shoppingRows, completedMeal, repeatSelection } from '../src/lib/meal.js'
test('只合并可直接相加的数量', () => {
  const recipes = [2, 3].map(n => ({ recipe_id: String(n), name: '菜' + n, ingredients: [
    { name: '蛋', amount: { kind: 'exact', unit: '个', value: String(n) } },
    { name: '盐', quantity: '适量' },
    { name: '油', amount: { kind: 'exact', unit: n === 2 ? '克' : '毫升', value: '1' } }
  ] }))
  const rows = shoppingRows(recipes)
  assert.equal(rows.length, 5)
  assert.equal(rows[0].quantity, '5')
  assert.equal(rows[1].quantity, '适量')
})
test('仅已完成餐可复用，跳过删除菜谱', () => {
  const s = timers()
  s.snapshot.recipes = { a: '炒蛋', b: '蒸蛋' }
  s.snapshot.recipe_snapshots = { a: { target_servings: 4 } }
  assert.equal(completedMeal(s), null)
  for (const state of Object.values(s.states)) state.status = 'completed'
  const meal = completedMeal(s)
  assert.deepEqual(repeatSelection(meal, [{ recipe_id: 'a' }]), { ids: ['a'], servings: { a: 4 }, missing: ['蒸蛋'] })
  s.status = 'exited'
  assert.equal(completedMeal(s), null)
})
test('少量调料不能显示成零', () => {
  const [line] = shoppingRows([{ name: '汤', ingredients: [{ name: '香料', amount: { kind: 'exact', value: '0.001', unit: '克' } }] }])
  assert.equal(line.quantity, '不足 0.01')
})
