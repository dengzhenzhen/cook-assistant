import test from 'node:test'
import assert from 'node:assert/strict'
import { timeline, scheduleChart } from '../src/lib/timeline.js'

const snapshot = {
  origin: new Date(2026, 11, 26, 23, 50).toISOString(),
  request: { tasks: [{ id: 'a', name: '煮饭' }, { id: 'b', name: '打蛋' }] },
  plan: { tasks: [
    { task_id: 'c', start_seconds: 300, end_seconds: 420 },
    { task_id: 'a', start_seconds: 420, end_seconds: 2220 },
    { task_id: 'b', start_seconds: 420, end_seconds: 480 }
  ] }
}
test('relative labels ignore initial wait and identify actual overlap without assessment', () => {
  const result = timeline(snapshot)
  assert.equal(result.duration, '32 分钟')
  assert.equal(result.parallel[0].start, '开工后 2 分钟')
  assert.deepEqual(result.parallel.map(t => t.name), ['煮饭', '打蛋'])
  assert.equal(timeline({ ...snapshot, plan: { tasks: snapshot.plan.tasks.slice(0, 2) } }).parallel, null)
})
test('scheduled labels include waiting time and local calendar day', () => {
  const result = timeline({ ...snapshot, request: { ...snapshot.request, target_finish_seconds: 2220 } })
  assert.equal(result.first.start, '12月26日 23:55:00')
  assert.equal(result.finish, '12月27日 00:27:00')
})

test('chart shares a time scale, keeps concurrent tracks and separates dishes of the same name', () => {
  const rows = [
    { task_id: 'later', recipe_id: 'a', recipe: '汤', start_seconds: 240, end_seconds: 300 },
    { task_id: 'wait', recipe_id: 'a', recipe: '汤', start_seconds: 60, end_seconds: 240, attention: 'passive' },
    { task_id: 'mix', recipe_id: 'a', recipe: '汤', start_seconds: 120, end_seconds: 180 },
    { task_id: 'extra', recipe_id: 'b', recipe: '汤', start_seconds: 120, end_seconds: 300 }
  ]
  const [first, second] = scheduleChart(rows)
  assert.equal(first.tracks.length, 2)
  assert.deepEqual(first.tracks[0].bars.map(bar => [bar.left, bar.width, bar.waiting]), [['0%', '75%', true], ['75%', '25%', false]])
  assert.equal(second.tracks[0].bars[0].left, '25%')
  assert.equal(rows[0].task_id, 'later')
  assert.deepEqual(scheduleChart([]), [])
})
