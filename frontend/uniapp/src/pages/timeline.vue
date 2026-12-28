<script setup>
import { ref, computed } from 'vue'
import { onShow, onLoad } from '@dcloudio/uni-app'
import sample from '../lib/sample-meal.json'
import { loadGuest, startGuest } from '../lib/guest.js'
import { auth } from '../lib/client.js'
import { storage, getAccount } from '../lib/storage.js'
import { createSession, finished } from '../lib/session.js'
import { timeline } from '../lib/timeline.js'
import { uid, go, toast } from '../utils.js'
import MealIngredients from '../components/MealIngredients.vue'
import MenuAssessment from '../components/MenuAssessment.vue'

const snapshot = ref(null)
const summary = computed(() => timeline(snapshot.value))
const example = ref(false)
const suspended = ref(null)
const choosing = ref(false)
const signedIn = ref(false)
function begin(mode) {
  try {
    if (loadGuest()) { go('guest'); return }
    startGuest(mode)
    choosing.value = false
    go('guest')
  } catch (error) { toast(error.message || '无法保存体验进度，请检查本机空间') }
}
onLoad(options => { example.value = options.template === sample.template })
onShow(() => {
  choosing.value = false
  signedIn.value = Boolean(auth.value)
  suspended.value = example.value ? loadGuest() : null
  snapshot.value = example.value ? sample : getAccount() ? storage.get('latest_plan') : null
})
function useKitchen() {
  go(auth.value ? 'sample' : 'login', '?template=' + sample.template)
}

async function start() {
  if (example.value || !snapshot.value) return
  const active = storage.get('active_session')
  if (active?.document && active.document.status !== 'exited' && !finished(active.document)) {
    const result = await uni.showModal({ title: '已有烹饪会话', content: '开始新计划会替换本机当前会话。请先完成或恢复原会话。', showCancel: false })
    if (result) go('execute')
    return
  }
  try {
    const document = createSession(snapshot.value, uid())
    storage.set('active_session', { document, version: 0, mutation: uid() })
    go('execute')
  } catch (e) { toast(e.message || '无法开始计划。') }
}
</script>

<template>
  <view class="page timeline">
    <text class="title">烹饪时间线</text>
    <text v-if="example" class="subtitle">免登录体验 · 2 人份 · 1 人做饭 · 双灶、汤锅和两道菜共用的炒锅，另需菜刀、菜板和小碗</text>
    <view v-if="!summary.first" class="card muted">还没有保存的计划，请先生成烹饪计划。</view>
    <template v-else>
      <view class="card">
        <text class="step">共 {{ summary.duration }} · {{ summary.rows.length }} 步</text>
        <text class="line">{{ summary.first.start }}先做 {{ summary.first.name }}</text>
        <text class="line">预计{{ summary.finish }}开饭</text>
        <text v-if="summary.parallel" class="line">可以同时做「{{ summary.parallel[0].name }}」和「{{ summary.parallel[1].name }}」</text>
        <text v-else class="muted">按顺序逐步完成</text>
      </view>
      <MealIngredients :guest="example" :meal-id="example ? undefined : snapshot.origin" :snapshots="snapshot.recipe_snapshots" />
      <MenuAssessment :assessment="snapshot.menu_assessment" />
      <button v-if="snapshot.menu_assessment && (!snapshot.menu_assessment.within_time_target || !snapshot.menu_assessment.within_work_target)" class="secondary" @click="go('discover')">返回菜单调整</button>
      <view v-for="row in summary.rows" :key="row.task_id" class="card">
        <view class="row"><text class="muted">{{ row.recipe }}</text></view>
        <text class="step">{{ row.name }}</text>
        <text v-if="row.notes" class="muted">{{ row.notes }}</text>
        <text class="muted">{{ row.start }} 至 {{ row.end }} · {{ row.duration }}</text>
      </view>
      <view v-if="example" class="start guest-actions">
        <template v-if="choosing">
          <text class="section">选择体验方式</text>
          <button class="primary" @click="begin('demo')">快速演示 · 约 1 分钟</button>
          <text class="muted">24 倍加速，仅供演示，请勿用于实际烹饪。</text>
          <button class="secondary" @click="begin('real')">跟着做饭 · 真实计时</button>
          <button class="cancel" @click="choosing = false">取消</button>
        </template>
        <template v-else>
          <button v-if="suspended" class="primary" @click="go('guest')">{{ suspended.mode === 'demo' ? '继续快速演示' : '继续跟着做饭' }}</button>
          <button v-else class="primary" @click="choosing = true">开始体验</button>
          <button class="secondary" @click="useKitchen">用我的厨房做{{ signedIn ? '' : '（需登录）' }}</button>
        </template>
      </view>
      <button v-else class="primary start" @click="start">开始烹饪</button>
    </template>
  </view>
</template>

<style scoped>
.timeline { padding-bottom: calc(295rpx + env(safe-area-inset-bottom)); }
.line { display: block; line-height: 1.7; }
.start { position: fixed; bottom: calc(20rpx + env(safe-area-inset-bottom)); left: 32rpx; right: 32rpx; z-index: 2; }
.guest-actions { padding: 16rpx 24rpx; background: #fffefa; border-radius: 26rpx; box-shadow: 0 -6rpx 30rpx #22321b14; }
.guest-actions button { margin: 10rpx 0; }
.cancel { color: #526350; font-size: 28rpx; background: transparent; }
.step { display: block; font-size: 31rpx; font-weight: 650; margin: 12rpx 0; }
</style>
