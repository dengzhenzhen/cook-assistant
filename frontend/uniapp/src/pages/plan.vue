<script setup>
import { ref, computed } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { api, auth } from '../lib/client.js'
import { storage, selected } from '../lib/storage.js'
import { flushEdits, pendingEdits } from '../lib/outbox.js'
import { cachedRecipes, cacheRecipes, overlayPending } from '../catalog-cache.js'
import { errorText, go, tab } from '../utils.js'
import PageHeading from '../components/PageHeading.vue'
import CountStepper from '../components/CountStepper.vue'
import FoodArt from '../components/FoodArt.vue'
import { dishArt } from '../lib/art.js'
import MealIngredients from '../components/MealIngredients.vue'

const recipes = ref([])
const chosen = ref([])
const kitchen = ref(null)
const useTarget = ref(false)
const date = ref('')
const time = ref('')
const generating = ref(false)
const error = ref('')
const servings = ref({})
const previews = ref({})
const previewing = ref(false)
let previewSequence = 0
const chosenRecipes = computed(() => recipes.value.filter(r => chosen.value.includes(r.recipe_id)))

onShow(async () => {
  if (!auth.value) { go('login'); return }
  recipes.value = overlayPending(cachedRecipes(), pendingEdits())
  error.value = ''
  kitchen.value = storage.get('kitchen')
  chosen.value = selected.get()
  servings.value = storage.get('meal_servings') || {}
  previews.value = {}
  const next = new Date(Date.now() + 3600000)
  date.value = `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-${String(next.getDate()).padStart(2, '0')}`
  time.value = `${String(next.getHours()).padStart(2, '0')}:${String(next.getMinutes()).padStart(2, '0')}`
  try {
    kitchen.value = await api.kitchen(); storage.set('kitchen', kitchen.value)
    recipes.value = overlayPending(await api.recipes(), pendingEdits()); cacheRecipes(recipes.value)
  } catch (e) { if (!auth.value) go('login'); else error.value = errorText(e) }
})

function portion(recipe) { return servings.value[recipe.recipe_id] ?? recipe.servings }
const diners = computed(() => {
  const first = chosenRecipes.value[0]
  if (!first) return 1
  const count = Math.round(Number(portion(first))) || 1
  return Math.max(1, Math.min(20, count))
})
const mixed = computed(() => chosenRecipes.value.some(recipe => Number(portion(recipe)) !== diners.value))
function setPortions(next) {
  servings.value = { ...servings.value, ...next }
  storage.set('meal_servings', servings.value)
  previews.value = {}
  previewSequence++
}
function forEveryone(delta) {
  const count = Math.max(1, Math.min(20, diners.value + delta))
  setPortions(Object.fromEntries(chosenRecipes.value.map(recipe => [recipe.recipe_id, count])))
}
function changePortion(recipe, event) {
  const value = event.detail.value === '' ? '' : Number(event.detail.value)
  setPortions({ [recipe.recipe_id]: value })
}
function portionSelection() {
  const values = Object.fromEntries(chosenRecipes.value.map(recipe => [recipe.recipe_id, Number(portion(recipe))]))
  if (Object.values(values).some(value => !Number.isInteger(value) || value < 1 || value > 20)) throw new Error('本餐份数需为 1–20 的整数。')
  return values
}
async function preview() {
  if (previewing.value) return
  previewing.value = true; error.value = ''
  const sequence = ++previewSequence
  try {
    const values = portionSelection()
    await flushEdits()
    if (pendingEdits().length) throw new Error('请先联网同步菜谱修改或处理冲突，再预览本餐用量。')
    const results = await Promise.all(chosenRecipes.value.map(recipe => api.scaleRecipe(recipe.recipe_id, values[recipe.recipe_id])))
    if (sequence === previewSequence) previews.value = Object.fromEntries(results.map(result => [result.recipe_id, result]))
  } catch (e) { error.value = errorText(e) }
  finally { previewing.value = false }
}

async function generate() {
  if (generating.value || !chosenRecipes.value.length || !kitchen.value) return
  generating.value = true; error.value = ''
  try {
    await flushEdits()
    if (pendingEdits().length) throw new Error('本机有未同步的菜谱或厨房修改，请先联网同步或处理冲突。')
    const target = useTarget.value ? new Date(`${date.value}T${time.value}:00`).toISOString() : null
    const recipeIds = chosenRecipes.value.map(r => r.recipe_id)
    const constraints = storage.get('meal_constraints')
    const sameMenu = constraints?.recipe_ids?.length === recipeIds.length && recipeIds.every(id => constraints.recipe_ids.includes(id))
    const preferences = sameMenu ? { mode: constraints.mode, time_minutes: constraints.time_minutes, effort: constraints.effort } : null
    const snapshot = await api.plan(recipeIds, kitchen.value.kitchen_id, target, portionSelection(), preferences)
    storage.set('latest_plan', snapshot)
    go('timeline')
  } catch (e) { error.value = errorText(e) }
  finally { generating.value = false }
}
</script>

<template>
  <view class="page with-dock">
    <PageHeading :title="chosenRecipes.length ? '今晚做 ' + chosenRecipes.length + ' 道菜' : '今晚吃点什么？'" kind="rice" hint="确认份量、厨房和开饭时间。" />
    <view v-if="!chosenRecipes.length" class="card">
      <text class="subtitle">还没选菜，去菜谱页挑几道吧。</text>
      <button class="primary" @click="tab('recipes')">去挑菜</button>
    </view>
    <template v-else>
      <view class="card menu">
        <view class="row portions">
          <view class="grow"><text class="caption">就餐人数</text><text class="muted">{{ mixed ? '各菜份量不同' : '同时调整所有菜' }}</text></view>
          <CountStepper label="就餐人数" :value="diners" @change="forEveryone" />
        </view>
        <text v-if="mixed" class="link reset" @click="forEveryone(0)">以第一道菜为准，统一为 {{ diners }} 人份</text>
        <view v-for="recipe in chosenRecipes" :key="recipe.recipe_id" class="rule-row row dish">
          <view class="thumb"><FoodArt :kind="dishArt(recipe.name)" /></view>
          <view class="grow"><text class="caption">{{ recipe.name }}</text><text class="muted">原配方 {{ recipe.servings }} 人份 · {{ recipe.tasks?.length || 0 }} 步</text></view>
          <label class="portion"><input class="input amount" :value="portion(recipe)" type="number" :aria-label="recipe.name + '本餐份数'" @input="changePortion(recipe, $event)" />人份</label>
        </view>
        <view class="row links">
          <text class="link action-link" @click="tab('recipes')">调整菜单 ›</text>
          <button class="text-action" :disabled="previewing" @click="preview">{{ previewing ? '正在换算…' : '预览本餐食材用量' }}</button>
        </view>
      </view>
      <text v-if="Object.keys(previews).length" class="muted">已按食材分别换算。步骤中的数字保持原样，请核对时长、火候和锅具容量。</text>
      <MealIngredients :snapshots="previews" />
    </template>
    <view class="card settings">
      <view class="row rule-row" @click="go('kitchen')"><text class="caption">我的厨房</text><text class="muted">{{ kitchen ? kitchen.cook_count + ' 人做饭 · ' + (kitchen.capacities?.burner || 0) + ' 个灶眼' : '读取中' }} ›</text></view>
      <view class="rule-row">
        <view class="row"><text class="caption">指定开饭时间</text><switch :checked="useTarget" color="#184c35" @change="useTarget = $event.detail.value" /></view>
        <view v-if="useTarget" class="row time-picker"><picker mode="date" :value="date" @change="date = $event.detail.value"><text class="chip">{{ date }} ›</text></picker><picker mode="time" :value="time" @change="time = $event.detail.value"><text class="chip">{{ time }} ›</text></picker></view>
        <text v-else class="muted">默认按尽快完成安排。</text>
      </view>
    </view>
    <view class="split-actions">
      <button class="text-action" @click="go('execute')">恢复烹饪会话</button>
      <button class="text-action" @click="go('timeline')">查看上次计划</button>
    </view>
    <view v-if="chosenRecipes.length" class="dock tab-dock">
      <text v-if="error" class="error plan-error">{{ error }}</text>
      <button class="primary" :disabled="generating || !kitchen" @click="generate">{{ generating ? '正在安排锅灶和时间…' : '生成烹饪计划' }}</button>
    </view>
    <text v-else-if="error" class="error">{{ error }}</text>
  </view>
</template>

<style scoped>
.menu, .settings { padding-top: 6rpx; padding-bottom: 6rpx; }
.portions { padding: 22rpx 0; }
.reset { display: block; padding-bottom: 20rpx; }
.dish { gap: 14rpx; }
.dish .thumb { width: 92rpx; height: 84rpx; }
.portion { display: flex; gap: 10rpx; align-items: center; font-size: 13px; color: #586b5b; }
.amount { width: 46px; margin: 0; padding: 0; text-align: center; font-weight: 600; }
.action-link { line-height: 44px; }
.links { border-top: 1px solid #e1e3d5; }
.links .text-action { padding-left: 0; padding-right: 0; }
.time-picker { justify-content: flex-start; margin-top: 12rpx; }
.plan-error { margin-top: 0; max-height: 18vh; overflow-y: auto; }
</style>
