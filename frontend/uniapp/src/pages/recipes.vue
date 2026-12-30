<script setup>
import FoodArt from '../components/FoodArt.vue'
import { dishArt } from '../lib/art.js'
import { ref, computed } from 'vue'
import { onShow, onPullDownRefresh } from '@dcloudio/uni-app'
import { api, auth } from '../lib/client.js'
import sample from '../lib/sample-meal.json'
import { finished } from '../lib/session.js'
import { storage, selected } from '../lib/storage.js'
import { queueEdit, flushEdits, pendingEdits } from '../lib/outbox.js'
import { cachedRecipes, cacheRecipes, overlayPending } from '../catalog-cache.js'
import { errorText, go, tab, toast } from '../utils.js'

import { loadGuest } from '../lib/guest.js'
const guest = ref(null)
const resumable = ref(false)
const recipes = ref([])
const chosen = ref([])
const loading = ref(false)
const error = ref('')
const filter = ref('all')
const keyword = ref('')
const opened = ref('')
const shown = computed(() => {
  const query = keyword.value.trim().toLowerCase()
  return recipes.value.filter(recipe => {
    if (filter.value === 'favorite' && !recipe.favorite) return false
    if (filter.value === 'selected' && !chosen.value.includes(recipe.recipe_id)) return false
    return !query || [recipe.name, ...(recipe.ingredients || []).map(item => item.name)]
      .some(name => name?.toLowerCase().includes(query))
  })
})
const hero = computed(() => {
  if (resumable.value) return { title: '接着做饭吧', hint: '上次的进度已保留', art: 'pot', action: '继续做饭' }
  if (chosen.value.length) return { title: '今晚吃这几道', hint: '确认份量，安排下锅顺序', art: 'rice', action: '已选 ' + chosen.value.length + ' 道 · 安排做饭' }
  return { title: '今天想吃什么？', hint: '按时间和人数搭配一桌菜', art: 'basket', action: '帮我推荐一桌菜' }
})
function primaryAction() {
  if (resumable.value) go('execute')
  else if (chosen.value.length) tab('plan')
  else go('discover')
}
async function load() {
  guest.value = loadGuest()
  resumable.value = false
  if (!auth.value) {
    recipes.value = []; chosen.value = []; keyword.value = ''; filter.value = 'all'; opened.value = ''
    uni.stopPullDownRefresh()
    go('login')
    return
  }
  const session = storage.get('active_session')?.document
  resumable.value = Boolean(session && session.status !== 'exited' && !finished(session))
  chosen.value = selected.get()
  recipes.value = overlayPending(cachedRecipes(), pendingEdits())
  loading.value = true
  try {
    recipes.value = overlayPending(await api.recipes(), pendingEdits())
    cacheRecipes(recipes.value)
    error.value = ''
  } catch (e) { if (!auth.value) { recipes.value = []; go('login') } else error.value = errorText(e) }
  finally { loading.value = false; uni.stopPullDownRefresh() }
}
onShow(load)
onPullDownRefresh(load)

function toggle(recipe) {
  selected.toggle(recipe.recipe_id)
  chosen.value = selected.get()
}

async function favorite(recipe) {
  const updated = { ...recipe, favorite: !recipe.favorite }
  try {
    queueEdit('recipe', recipe, updated)
    recipes.value = recipes.value.map(r => r.recipe_id === updated.recipe_id ? updated : r)
    cacheRecipes(recipes.value)
    try { await flushEdits() } catch (_) { toast('收藏已保存到本机，联网后同步。') }
  } catch (e) { toast(errorText(e)) }
}

function edit(recipe) { go('editor', `?id=${encodeURIComponent(recipe.recipe_id)}`) }
</script>

<template>
  <view class="page">
    <view class="forest menu-hero">
      <view class="row">
        <view class="grow">
          <text class="eyebrow">开饭 · 今日菜单</text>
          <text class="title">{{ hero.title }}</text>
          <text class="subtitle">{{ hero.hint }}</text>
        </view>
        <view class="hero-art"><FoodArt :kind="hero.art" /></view>
      </view>
      <button class="primary" @click="primaryAction">{{ hero.action }}</button>
    </view>
    <view v-if="resumable || chosen.length" class="row alternatives">
      <text class="link" @click="go('discover')">推荐一桌菜 ›</text>
      <text v-if="resumable && chosen.length" class="link" @click="tab('plan')">已选 {{ chosen.length }} 道 · 安排做饭 ›</text>
    </view>
    <view class="shortcuts">
      <button class="shortcut" @click="go('discover', '?by=ingredients')"><view class="shortcut-art"><FoodArt kind="tomato" /></view>按食材找菜</button>
      <button class="shortcut" @click="go('import')"><view class="shortcut-art"><FoodArt kind="book" /></view>导入菜谱</button>
      <button class="shortcut" @click="go('editor')"><view class="shortcut-art"><FoodArt kind="board" /></view>手动创建</button>
    </view>
    <button v-if="guest" class="secondary" @click="go('guest')">{{ guest.mode === 'demo' ? '继续快速演示' : '继续跟着做饭' }}</button>
    <button v-else-if="!recipes.length && !loading" class="secondary" @click="go('timeline', '?template=' + sample.template)">看看两菜一汤怎么做</button>
    <view class="row shelf"><text class="section">我的菜谱</text><text class="muted">共 {{ recipes.length }} 道</text></view>
    <view class="search row">
      <view class="lens" />
      <input v-model="keyword" class="grow" placeholder="搜索菜名或食材" confirm-type="search" />
      <text v-if="keyword" class="link clear" @click="keyword = ''">清空</text>
    </view>
    <view class="filters"><text v-for="item in [['all','全部'],['favorite','收藏'],['selected','今晚想做']]" :key="item[0]" class="chip" :class="{ active: filter === item[0] }" @click="filter = item[0]">{{ item[1] }}</text></view>
    <view v-if="error" class="error" @click="load">{{ error }}（已显示本地缓存） · 点击重试</view>
    <text v-if="loading && !recipes.length" class="muted">正在加载菜谱…</text>
    <view v-for="recipe in shown" :key="recipe.recipe_id" class="card recipe">
      <view class="row">
        <view class="row grow" @click="opened = opened === recipe.recipe_id ? '' : recipe.recipe_id">
          <view class="thumb"><FoodArt :kind="dishArt(recipe.name)" /></view>
          <view class="grow">
            <text class="caption recipe-name">{{ recipe.name }}</text>
            <text class="muted">{{ recipe.servings }} 人份 · {{ recipe.tasks?.length || 0 }} 步 {{ opened === recipe.recipe_id ? '⌃' : '›' }}</text>
          </view>
        </view>
        <button class="select" :class="{ picked: chosen.includes(recipe.recipe_id) }" @click="toggle(recipe)">{{ chosen.includes(recipe.recipe_id) ? '✓ 已选' : '＋ 今晚做' }}</button>
      </view>
      <view v-if="opened === recipe.recipe_id" class="details">
        <text v-if="recipe.ingredients?.length" class="subtitle">{{ recipe.ingredients.map(item => item.name).join('、') }}</text>
        <text v-for="(task, index) in recipe.tasks" :key="task.id" class="subtitle">{{ index + 1 }}. {{ task.name }}</text>
      </view>
      <view class="row recipe-actions">
        <button class="text-action" :class="{ saved: recipe.favorite }" @click="favorite(recipe)">{{ recipe.favorite ? '♥ 已收藏' : '♡ 收藏' }}</button>
        <button class="text-action" @click="edit(recipe)">编辑</button>
      </view>
    </view>
    <view v-if="!shown.length && !loading" class="card empty">
      <text class="subtitle">{{ !recipes.length ? '还没有菜谱，试试导入或手动创建。' : keyword ? '没有找到匹配的菜谱，换个关键词试试。' : filter === 'favorite' ? '在喜欢的菜谱上点收藏，就能在这里找到。' : '在菜谱上点「今晚做」，就能一起安排。' }}</text>
      <button v-if="recipes.length" class="text-action" @click="keyword = ''; filter = 'all'">查看全部菜谱</button>
    </view>
  </view>
</template>

<style scoped>
.menu-hero { padding: 26rpx 28rpx; }
.menu-hero .title { font-size: 45rpx; }
.menu-hero .subtitle { font-size: 13px; }
.hero-art { width: 223rpx; height: 192rpx; }
.alternatives .link { line-height: 44px; }
.shortcuts { display: flex; gap: 16rpx; margin: 22rpx 0; }
.shortcut { flex: 1; padding: 14rpx 0 18rpx; font-size: 14px; line-height: 1.5; background: #fffefa; border: 1px solid #e1e3d5; }
.shortcut-art { width: 110rpx; height: 92rpx; margin: 0 auto 8rpx; }
.shelf { margin: 32rpx 0 16rpx; }
.shelf .section { margin: 0; }
.search { min-height: 44px; background: #fffefa; border: 1px solid #dde0d3; border-radius: 22rpx; padding: 0 26rpx; gap: 24rpx; font-size: 15px; }
.clear { min-width: 44px; line-height: 44px; text-align: center; }
.lens { width: 22rpx; height: 22rpx; border: 2px solid #607662; border-radius: 50%; position: relative; }
.lens::after { content: ''; position: absolute; width: 12rpx; height: 2px; background: #607662; right: -10rpx; bottom: -4rpx; transform: rotate(45deg); }
.filters { margin: 12rpx 0; }
.filters .chip { padding: 0 28rpx; line-height: 44px; }
.recipe { padding: 20rpx 24rpx 0; }
.select { padding: 0 18rpx; font-size: 14px; color: #184c35; background: #e4edd9; line-height: 44px; margin: 0; }
.picked { background: #184c35; color: white; }
.details { padding: 20rpx 0 0; }
.recipe-actions { border-top: 1px solid #ecede3; margin-top: 16rpx; }
.recipe-actions .text-action { padding: 0 12rpx; min-width: 44px; line-height: 44px; }
.saved { color: #ac3d1f; }
.empty { text-align: center; }
</style>
