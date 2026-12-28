import test from 'node:test'
import assert from 'node:assert/strict'
import { reviewSteps, toolSummary } from '../src/lib/review.js'
import { editableIngredient, savedIngredient } from '../src/lib/ingredients.js'

test('ordinary review preserves timing, continuous groups, holds and scaling', () => {
  const recipe = { tasks: [
    { id: 'a', name: '热锅', duration_seconds: 95, dependencies: [] },
    { id: 'b', name: '炒菜', duration_seconds: 130, dependencies: ['a'] }
  ], continuous_groups: [{ task_ids: ['a', 'b'] }], holds: [{ resource: 'wok', start_task: 'a', end_task: 'b' }] }
  const original = JSON.stringify(recipe)
  assert.deepEqual(reviewSteps(recipe), {})
  assert.equal(toolSummary(recipe, recipe.tasks[0]), '炒锅')
  assert.equal(reviewSteps(recipe, { wok: 0 }).a.blocking, false)
  assert.equal(JSON.stringify(recipe), original)
  const ingredient = editableIngredient({ name: '油', scaling: { mode: 'power', exponent: 0.6 } })
  assert.deepEqual(savedIngredient(ingredient).scaling, ingredient.scaling)
  recipe.tasks[0].dependencies = ['b']
  assert.equal(reviewSteps(recipe).b.blocking, true)
  recipe.tasks[0].dependencies = ['unknown']
  recipe.tasks[1].duration_seconds = 0
  assert.match(reviewSteps(recipe).a.message, /不存在/)
  assert.match(reviewSteps(recipe).b.message, /时长/)
})
