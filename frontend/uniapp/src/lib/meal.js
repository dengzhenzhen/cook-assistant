import { finished } from './session.js'

export function shoppingRows(recipes) {
  const groups = new Map()
  for (const recipe of recipes) {
    for (const [index, item] of recipe.ingredients.entries()) {
      const amount = item.amount
      const unit = item.unit || amount?.unit
      const name = item.name.trim()
      const value = Number(amount?.value)
      const merge = amount?.kind === 'exact' && amount.value != null && value > 0 &&
        Number.isFinite(value) && name && unit && !item.warnings?.length &&
        (!amount.unit || amount.unit === unit) && item.factor !== null
      const key = JSON.stringify(merge ? [name, unit] : [recipe.recipe_id, index, name])
      const row = groups.get(key) || { name, unit, sources: [], total: 0, quantity: item.quantity || '待确认' }
      if (merge) {
        row.total += value
        row.quantity = row.total < 0.01 ? '不足 0.01' : String(Number(row.total.toFixed(2)))
      }
      row.sources.push(recipe.name)
      row.key = JSON.stringify([key, row.quantity, row.sources])
      groups.set(key, row)
    }
  }
  return [...groups.values()]
}

export function completedMeal(session, feedback = '') {
  if (session.status === 'exited' || !finished(session)) return null
  const shots = session.snapshot.recipe_snapshots || {}
  const dishes = Object.entries(session.snapshot.recipes || {}).map(([id, name]) =>
    ({ id, name, servings: shots[id]?.target_servings }))
  if (!dishes.length) return null
  return { id: session.id, dishes, feedback }
}

export function repeatSelection(meal, catalog) {
  const ids = [], missing = [], servings = {}
  for (const dish of meal.dishes) {
    const recipe = catalog.find(r => r.recipe_id === dish.id && r.confirmed !== false)
    if (!recipe) { missing.push(dish.name); continue }
    ids.push(dish.id)
    servings[dish.id] = dish.servings || recipe.servings
  }
  return { ids, missing, servings }
}
