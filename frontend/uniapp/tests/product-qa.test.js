import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { timeline } from '../src/lib/timeline.js'
import { startTask, extendTimer, tick, buildReplan, dueAlerts, completeTask } from '../src/lib/session.js'
import { shoppingRows, completedMeal, repeatSelection } from '../src/lib/meal.js'

test('只读示例的并行操作有实际交集，两道炒菜没有同时占用炒锅', () => {
  const sample = JSON.parse(readFileSync(new URL('../src/lib/sample-meal.json', import.meta.url)))
  const before = structuredClone(sample)
  const { rows, parallel } = timeline(sample)
  assert.equal(Object.keys(sample.recipes).length, 3)
  assert.ok(parallel[0].end_seconds > parallel[1].start_seconds)
  const wok = rows.filter(row => sample.request.tasks.find(t => t.id === row.task_id).resources.wok)
  assert.ok(new Set(wok.map(row => row.recipe)).size >= 2)
  for (let i = 1; i < wok.length; i++) assert.ok(wok[i - 1].end_seconds <= wok[i].start_seconds)
  assert.deepEqual(sample, before)
})

test('旧会话离线延时并暂停，重开后独占同一灶眼直到人工确认', () => {
  const at = seconds => new Date(seconds * 1000)
  const tasks = ['a', 'b'].map(id => ({ id, resources: { burner: 1 }, attention_type: 'passive', duration_seconds: 30 }))
  const session = {
    origin: at(0).toISOString(), states: { a: { started: 10, status: 'running' } },
    snapshot: { request: { tasks, capacities: { burner: 1 } },
      plan: { tasks: tasks.map(t => ({ task_id: t.id, start_seconds: 0 })) } }
  }
  assert.equal(extendTimer(session, 'b', 1, at(20)), false)
  assert.ok(extendTimer(session, 'a', 1, at(39)))
  session.paused = true
  const restored = JSON.parse(JSON.stringify(session))
  tick(restored, at(40))
  assert.deepEqual(dueAlerts(restored, at(40)), [])
  assert.equal(buildReplan(restored, at(40)).execution[0].remaining_seconds, 60)
  assert.deepEqual(dueAlerts(restored, at(100)).map(task => task.id), ['a'])
  restored.paused = false
  tick(restored, at(200))
  assert.deepEqual(dueAlerts(JSON.parse(JSON.stringify(restored)), at(200)), [])
  assert.equal(startTask(restored, 'b', at(200)), false)
  assert.ok(completeTask(restored, 'a', at(201)))
  assert.ok(startTask(restored, 'b', at(201)))
  assert.equal(startTask(restored, 'b', at(202)), false)
})

test('有警告的数量独列，修改份量使已备好的旧行失效', () => {
  const recipes = [1, 2].map(n => ({ recipe_id: String(n), name: '菜' + n, ingredients: [
    { name: '鸡蛋', quantity: String(n), amount: { kind: 'exact', unit: '个', value: n } }
  ] }))
  const [total] = shoppingRows(recipes)
  assert.deepEqual(total.sources, ['菜1', '菜2'])
  recipes[0].ingredients[0].amount.value = 4
  assert.notEqual(shoppingRows(recipes)[0].key, total.key)
  recipes[0].ingredients[0].warnings = ['请复核']
  assert.equal(shoppingRows(recipes).length, 2)
})

test('复用排除待审核菜，保留原餐份量且不带入旧会话状态', () => {
  const s = { id: 'old', states: { t: { status: 'completed', extra_seconds: 60 } },
    snapshot: { recipes: { a: '菜一', b: '菜二' }, recipe_snapshots: { a: { target_servings: 3 } },
      request: { tasks: [{ id: 't' }], target_finish_seconds: 99 } } }
  const before = structuredClone(s)
  const chosen = repeatSelection(completedMeal(s), [
    { recipe_id: 'a', confirmed: true, servings: 2 }, { recipe_id: 'b', confirmed: false }
  ])
  assert.deepEqual(chosen, { ids: ['a'], servings: { a: 3 }, missing: ['菜二'] })
  assert.deepEqual(s, before)
})
