<script setup>
import FoodArt from '../components/FoodArt.vue'
import { dishArt } from '../lib/art.js'
import { computed, ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { api, auth } from '../lib/client.js'
import { getAccount, selected, storage } from '../lib/storage.js'
import { pendingEdits, flushEdits, resolveEdit, discardEdit } from '../lib/outbox.js'
import { cachedRecipes, cacheRecipes } from '../catalog-cache.js'
import { errorText, go, tab, toast } from '../utils.js'

import { repeatSelection } from '../lib/meal.js'
const savedSample = ref(null)
const lastMeal = ref(null)
const accountId = ref('')
const menus = computed(() => [
  { title: '已保存 · 两菜一汤', meal: savedSample.value, action: '使用这份菜单' },
  { title: '上次做过', meal: lastMeal.value, action: '再做一次' }
].filter(entry => entry.meal))
const repeating = ref(false)
async function repeat(meal) {
  if (repeating.value || !meal) return
  const owner = getAccount()
  repeating.value = true
  try {
    const catalog = await api.recipes()
    if (owner !== getAccount()) return
    const { ids, missing, servings } = repeatSelection(meal, catalog)
    if (!ids.length) { toast('上次的菜已删除或未确认，请重新选菜'); return }
    const notice = missing.length ? '将跳过已删除或未确认的菜：' + missing.join('、') + '。' : ''
    const result = await uni.showModal({ title: '再做一次', content: notice + '用这份菜单和份量替换当前选菜？请在做饭页确认本次厨房和时间。' })
    if (!result.confirm || owner !== getAccount()) return
    storage.set('meal_servings', servings)
    storage.remove('meal_constraints')
    selected.set(ids)
    tab('plan')
  } catch (error) { toast(errorText(error)) }
  finally { repeating.value = false }
}

const status = ref(null)
const profile = ref(null)
const pending = ref([])
onShow(async () => {
  if (!auth.value) { go('login'); return }
  accountId.value = getAccount()
  profile.value = null
  status.value = null
  savedSample.value = storage.get('saved_sample')
  lastMeal.value = storage.get('last_completed_meal')
  pending.value = pendingEdits()
  try { status.value = await api.aiStatus(); profile.value = await api.profile() }
  catch (e) { if (!auth.value) go('login'); else toast(errorText(e)) }
})

async function syncEdits() {
  try { await flushEdits(); pending.value = pendingEdits(); toast(pending.value.length ? '仍有未同步编辑' : '编辑已同步') }
  catch (e) { pending.value = pendingEdits(); toast(errorText(e)) }
}
async function resolve(index, keepLocal) {
  const edit = pending.value[index]
  if (!edit) return
  try {
    const remote = edit.kind === 'recipe' ? await api.getRecipe(edit.document.recipe_id) : await api.kitchen()
    if (keepLocal) { resolveEdit(index, remote, edit.document); await syncEdits() }
    else {
      discardEdit(index)
      if (edit.kind === 'recipe') cacheRecipes([remote, ...cachedRecipes().filter(r => r.recipe_id !== remote.recipe_id)])
      else storage.set('kitchen', remote)
      pending.value = pendingEdits(); toast('已采用云端版本')
    }
  } catch (e) { toast(errorText(e)) }
}

async function logout() {
  selected.clear()
  try { await api.logout() } catch (_) { /* local session is cleared by client */ }
  tab('recipes')
}
</script>

<template>
  <view class="page">
    <view class="forest row">
      <view class="grow">
        <text class="eyebrow">我的开饭</text>
        <text class="title">{{ profile?.name || '我的账号' }}</text>
        <text class="muted">{{ accountId }}</text>
      </view>
      <view class="portrait"><FoodArt kind="rice" /></view>
    </view>
    <view class="card account-tools">
      <view class="row rule-row" @click="go('kitchen')">
        <view class="thumb"><FoodArt kind="pot" /></view>
        <view class="grow"><text class="caption">我的厨房</text><text class="muted">配置厨具和做饭人数</text></view>
        <text class="arrow">›</text>
      </view>
      <view class="row rule-row" @click="go('execute')">
        <view class="thumb"><FoodArt kind="board" /></view>
        <view class="grow"><text class="caption">恢复烹饪会话</text><text class="muted">查看本机或云端进度</text></view>
        <text class="arrow">›</text>
      </view>
    </view>
    <view v-for="entry in menus" :key="entry.title" class="card">
      <text class="section">{{ entry.title }}</text>
      <view v-for="dish in entry.meal.dishes" :key="dish.id" class="row saved-dish">
        <view class="small-art"><FoodArt :kind="dishArt(dish.name)" /></view>
        <text class="grow">{{ dish.name }}</text>
        <text v-if="dish.servings" class="muted">{{ dish.servings }} 人份</text>
      </view>
      <text v-if="entry.meal.feedback" class="muted">上次反馈 · {{ entry.meal.feedback }}</text>
      <button class="secondary" :disabled="repeating" @click="repeat(entry.meal)">{{ entry.action }}</button>
    </view>
    <text class="section">账号与同步</text>
    <view v-if="pending.length" class="card"><text class="section">待同步编辑 {{ pending.length }}</text><button class="secondary" @click="syncEdits">重试同步</button>
      <view v-for="(edit, index) in pending" :key="index" class="pending"><text>{{ edit.kind === 'recipe' ? edit.document.name : '厨房配置' }} · {{ edit.status === 'conflict' ? '云端冲突' : '等待同步' }}</text>
        <view v-if="edit.status === 'conflict'"><button class="secondary" @click="resolve(index, true)">保留本机并覆盖云端</button><button class="secondary" @click="resolve(index, false)">采用云端</button></view>
      </view>
    </view>
    <view class="card">
      <text class="caption">AI 菜谱解析</text>
      <text v-if="status && status.daily_limit != null" class="muted">今日已使用 {{ status.daily_used }} / {{ status.daily_limit }} 次 · {{ status.configured ? '已配置' : '未配置' }}</text>
      <text v-else class="muted">暂无用量信息</text>
      <text v-if="!pending.length" class="sync">本机暂无待同步编辑</text>
    </view>
    <button class="text-action danger" @click="logout">退出登录</button>
  </view>
</template>

<style scoped>
.portrait { width: 170rpx; height: 150rpx; }
.account-tools { padding-top: 0; padding-bottom: 0; }
.arrow { font-size: 25px; color: #586b5b; }
.small-art { width: 76rpx; height: 70rpx; }
.saved-dish { margin: 10rpx 0; }
.sync { padding-top: 22rpx; border-top: 1px solid #e1e3d5; margin-top: 22rpx; display: block; color: #266143; font-size: 14px; }
.muted { display: block; line-height: 1.65; }
.pending { padding: 20rpx 0; border-top: 1rpx solid #e6e7df; }
</style>
