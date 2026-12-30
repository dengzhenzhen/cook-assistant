<script setup>
import FoodArt from '../components/FoodArt.vue'
import MealSchedule from '../components/MealSchedule.vue'
import { ref, computed } from 'vue'
import { onShow, onLoad } from '@dcloudio/uni-app'
import sample from '../lib/sample-meal.json'
import { loadGuest, startGuest } from '../lib/guest.js'
import { auth } from '../lib/client.js'
import { storage, getAccount } from '../lib/storage.js'
import { createSession, finished } from '../lib/session.js'
import { timeline } from '../lib/timeline.js'
import { uid, go, toast, tab } from '../utils.js'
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
  <view class="page with-dock" :class="{ example }">
    <view v-if="!summary.first" class="card">
      <text class="subtitle">还没有保存的计划，请先生成烹饪计划。</text>
      <button class="primary" @click="tab('plan')">去安排做饭</button>
    </view>
    <template v-else>
      <view class="forest">
        <view class="row">
          <view class="grow">
            <text class="eyebrow">{{ example ? '两菜一汤 · 免登录体验' : '本餐烹饪计划' }}</text>
            <text class="title">{{ summary.duration }} · {{ summary.rows.length }} 步</text>
            <text class="subtitle">{{ example ? '2 人份 · 1 人做饭' : '预计' + summary.finish + '开饭' }}</text>
          </view>
          <view class="plan-art"><FoodArt :kind="example ? 'eggs' : 'pot'" /></view>
        </view>
        <text class="first">{{ summary.first.start === '开工' ? '第一步' : summary.first.start + ' 开始' }} · {{ summary.first.name }}</text>
      </view>
      <MealSchedule :summary="summary" />
      <text v-if="example" class="muted">厨具需双灶、汤锅、炒锅、菜刀、菜板和小碗。</text>
      <MealIngredients :guest="example" :meal-id="example ? undefined : snapshot.origin" :snapshots="snapshot.recipe_snapshots" />
      <MenuAssessment :assessment="snapshot.menu_assessment" />
      <button v-if="snapshot.menu_assessment && (!snapshot.menu_assessment.within_time_target || !snapshot.menu_assessment.within_work_target)" class="secondary" @click="go('discover')">返回菜单调整</button>
      <text class="section">全部步骤</text>
      <view class="card steps">
        <view v-for="(row, i) in summary.rows" :key="row.task_id" class="rule-row step">
          <text class="sequence">{{ i + 1 }}</text>
          <view class="grow">
            <view class="row"><text class="link">{{ row.recipe }}</text><text class="muted">{{ row.duration }}</text></view>
            <text class="caption">{{ row.name }}</text>
            <text v-if="row.notes" class="subtitle">{{ row.notes }}</text>
            <text class="muted">{{ row.start }} 至 {{ row.end }}</text>
          </view>
        </view>
      </view>
      <view v-if="choosing" class="shade" @click="choosing = false" />
      <view v-if="example" class="dock" :class="{ sheet: choosing }">
        <template v-if="choosing">
          <view class="row sheet-title"><text class="caption">选择体验方式</text><button class="text-action" @click="choosing = false">取消</button></view>
          <button class="primary" @click="begin('demo')">快速演示 · 约 1 分钟</button>
          <text class="caution">24 倍加速，仅供演示，请勿用于实际烹饪。</text>
          <button class="secondary" @click="begin('real')">跟着做饭 · 真实计时</button>
        </template>
        <template v-else>
          <button v-if="suspended" class="primary" @click="go('guest')">{{ suspended.mode === 'demo' ? '继续快速演示' : '继续跟着做饭' }}</button>
          <button v-else class="primary" @click="choosing = true">开始体验</button>
          <button class="text-action kitchen" @click="useKitchen">用我的厨房做{{ signedIn ? '' : '（需登录）' }}</button>
        </template>
      </view>
      <view v-else class="dock"><button class="primary" @click="start">开始烹饪</button></view>
    </template>
  </view>
</template>

<style scoped>
.page.example { padding-bottom: calc(264rpx + env(safe-area-inset-bottom)); }
.plan-art { width: 192rpx; height: 168rpx; }
.first { display: block; border-top: 1px solid #ffffff36; padding-top: 18rpx; margin-top: 20rpx; font-size: 15px; }
.steps { padding-top: 0; padding-bottom: 0; }
.step { display: flex; gap: 20rpx; }
.step .caption { margin: 8rpx 0; font-size: 16px; }
.sequence { min-width: 54rpx; height: 54rpx; line-height: 54rpx; text-align: center; border-radius: 50%; background: #e4edd9; color: #184c35; font-size: 14px; font-weight: 650; }
.shade { position: fixed; top: 0; left: 0; right: 0; bottom: 0; z-index: 4; background: rgba(16,37,24,.38); }
.dock.sheet { border-radius: 36rpx 36rpx 0 0; padding-bottom: calc(32rpx + env(safe-area-inset-bottom)); }
.sheet-title { margin-bottom: 12rpx; }
.sheet-title .text-action { padding-right: 0; }
.caution { display: block; color: #a33d1e; font-size: 14px; text-align: center; margin-top: 12rpx; }
.kitchen { padding-bottom: 12rpx; }
</style>
