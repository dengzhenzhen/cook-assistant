<script setup>
import FoodArt from '../components/FoodArt.vue'
import { dishArt } from '../lib/art.js'
import CountStepper from '../components/CountStepper.vue'
import { ref, computed } from 'vue'
import { onLoad, onShow, onUnload } from '@dcloudio/uni-app'
import sample from '../lib/sample-meal.json'
import { api } from '../lib/client.js'
import { storage, getAccount, selected } from '../lib/storage.js'
import { flushEdits, pendingEdits } from '../lib/outbox.js'
import { errorText, go, tab, resourceNames } from '../utils.js'

const kitchen = ref(null)
const diners = ref(2)
const busy = ref(false)
const error = ref('')
const existing = ref(0)
const missing = computed(() => Object.keys(sample.request.capacities)
  .filter(key => !(kitchen.value?.capacities?.[key] > 0)).map(key => resourceNames[key]).join('、'))
const saveOnly = ref(false)
let owner
onLoad(options => {
  saveOnly.value = options.saveSample === '1'
  if (saveOnly.value || options.template === sample.template) owner = getAccount()
})
onUnload(() => { owner = null })
function current() { return owner && owner === getAccount() }

async function load() {
  kitchen.value = null
  if (!current()) { error.value = '请重新打开示例。'; return }
  if (saveOnly.value) return
  existing.value = selected.get().length
  error.value = ''
  try {
    const remote = await api.kitchen()
    if (current()) kitchen.value = pendingEdits().find(row => row.kind === 'kitchen')?.document || remote
  } catch (cause) { error.value = errorText(cause) }
}
onShow(load)

async function saveMenu() {
  if (busy.value || !current()) return
  busy.value = true
  error.value = ''
  try {
    const recipes = await api.importTemplate(sample.template)
    if (!current()) return
    const dishes = recipes.map(r => ({ id: r.recipe_id, name: r.name, servings: 2 }))
    storage.set('saved_sample', { dishes })
    tab('mine')
  } catch (cause) { error.value = errorText(cause) }
  finally { busy.value = false }
}

async function confirm() {
  if (busy.value || !current() || !kitchen.value || missing.value) return
  const count = Number(diners.value)
  if (!Number.isInteger(count) || count < 1 || count > 20) { error.value = '请填写 1–20 人。'; return }
  busy.value = true
  error.value = ''
  try {
    await flushEdits()
    if (!current()) return
    if (pendingEdits().length) throw new Error('请先在“我的”处理同步冲突。')
    const recipes = await api.importTemplate(sample.template)
    if (!current()) return
    const ids = recipes.map(recipe => recipe.recipe_id)
    const plan = await api.plan(ids, kitchen.value.kitchen_id, null, Object.fromEntries(ids.map(id => [id, count])))
    if (!current()) return
    storage.set('latest_plan', plan)
    uni.redirectTo({ url: '/pages/timeline' })
  } catch (cause) { error.value = errorText(cause) + ' 可调整厨房后重试，或返回菜谱换菜。' }
  finally { busy.value = false }
}
</script>

<template>
  <view class="page">
    <text class="eyebrow">示例菜单 · 两菜一汤</text>
    <text class="title">{{ saveOnly ? '保存两菜一汤' : '用我的厨房做' }}</text>
    <view class="card dishes">
      <view v-for="(name, id) in sample.recipes" :key="id" class="dish">
        <view class="dish-art"><FoodArt :kind="dishArt(name)" /></view>
        <text>{{ name }}</text>
      </view>
    </view>
    <text class="subtitle">这三道菜会加入当前账号，已有副本保留你的修改。</text>
    <template v-if="saveOnly">
      <view class="card">
        <text class="caption">2 人份 · 仅保存菜单</text>
        <text class="subtitle">菜单组合保存在本机「我的」，不会上传体验记录或替换当前选菜。</text>
      </view>
      <text v-if="error" class="error">{{ error }}</text>
      <button class="primary" :disabled="busy" @click="saveMenu">确认保存菜单</button>
      <button class="text-action" :disabled="busy" @click="tab('recipes')">返回首页</button>
    </template>
    <template v-else>
      <view class="card row">
        <text class="caption">就餐人数</text>
        <CountStepper :value="diners" label="就餐人数" @change="diners += $event" />
      </view>
      <view v-if="kitchen" class="card">
        <view class="row"><text class="caption">{{ kitchen.cook_count }} 人做饭 · {{ kitchen.capacities.burner || 0 }} 个灶眼</text><text class="link" @click="go('kitchen')">调整厨房 ›</text></view>
        <text class="subtitle">至少需要一个灶眼、炒锅、汤锅、菜刀、菜板和小碗。</text>
        <text v-if="missing" class="error">缺少{{ missing }}，请换菜或调整厨房。</text>
      </view>
      <text class="muted">仅为这三道菜重新排程，保留原有 {{ existing }} 道选菜和当前烹饪会话。</text>
      <text v-if="error" class="error">{{ error }}</text>
      <button v-if="!kitchen" class="secondary" @click="load">重新读取厨房</button>
      <button class="primary" :disabled="busy || !kitchen || !!missing" @click="confirm">{{ busy ? '正在排程…' : '确认加入并生成计划' }}</button>
      <button class="text-action" :disabled="busy" @click="tab('recipes')">返回菜谱换菜</button>
    </template>
  </view>
</template>

<style scoped>
.dishes { display: flex; justify-content: space-around; gap: 12rpx; padding: 24rpx 12rpx; }
.dish { flex: 1; text-align: center; font-size: 14px; font-weight: 600; }
.dish-art { height: 154rpx; margin: 0 6rpx 14rpx; }
.card .subtitle { margin-top: 12rpx; }
</style>
