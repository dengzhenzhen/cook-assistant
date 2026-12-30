<script setup>
import { computed } from 'vue'
import { hasCountdown } from '../lib/session.js'
import { formatSeconds } from '../utils.js'
import { dishArt } from '../lib/art.js'
import FoodArt from './FoodArt.vue'
import HoldToComplete from './HoldToComplete.vue'

const props = defineProps({ task: Object, recipe: String, left: Number, demo: Boolean, automatic: Boolean, disabled: Boolean })
defineEmits(['complete', 'extend'])
const countdown = computed(() => hasCountdown(props.task))
const due = computed(() => props.left <= 0)
const estimate = computed(() => {
  const seconds = props.task.duration_seconds
  if (props.demo) return '演示剩余 ' + formatSeconds(props.left)
  return seconds % 60 === 0 ? '约 ' + seconds / 60 + ' 分钟' : '预计 ' + formatSeconds(seconds)
})
const art = computed(() => {
  if (/切|洗|剥|削|拍碎|去皮/.test(props.task.name)) return 'board'
  return dishArt(props.recipe || props.task.name)
})
</script>

<template>
  <view v-if="!countdown" class="work">
    <view class="work-body">
      <view class="work-copy">
        <text class="work-recipe">现在做{{ recipe ? ' · ' + recipe : '' }}</text>
        <text class="work-title" :class="{ long: task.name.length > 15 }">{{ task.name }}</text>
        <view class="estimate"><view class="clock"><view class="hands" /></view><text>{{ estimate }}</text></view>
      </view>
      <view class="work-art"><FoodArt :kind="art" /></view>
    </view>
    <text v-if="task.notes" class="work-notes">{{ task.notes }}</text>
    <HoldToComplete :disabled="disabled" @complete="$emit('complete')" />
  </view>
  <view v-else class="timer-panel" :class="{ due }">
    <view class="timer-heading">
      <view class="timer-art"><FoodArt :kind="dishArt(recipe || task.name)" /></view>
      <text class="timer-recipe">{{ recipe || '烹饪计时' }}</text>
      <text class="badge">{{ due ? '已到时' : '计时中' }}</text>
    </view>
    <view class="timer-line">
      <text class="digits" :class="{ wide: left >= 6000 }">{{ formatSeconds(left) }}</text>
      <button class="extend" :disabled="disabled" @click="$emit('extend', 1)">+1 分钟</button>
      <button class="extend" :disabled="disabled" @click="$emit('extend', 3)">+3 分钟</button>
    </view>
    <view class="timer-detail">
      <text class="instruction">{{ task.name }}</text>
      <view v-if="!due" class="early-action">
        <HoldToComplete early :disabled="disabled" @complete="$emit('complete')" />
      </view>
    </view>
    <text v-if="task.notes" class="timer-notes">{{ task.notes }}</text>
    <text v-if="automatic" class="timer-notes">设备自动运行，结束后 60 秒自动确认</text>
    <template v-if="due">
      <text class="due-message">计时已到，请检查后确认。</text>
      <HoldToComplete :disabled="disabled" @complete="$emit('complete')" />
    </template>
  </view>
</template>

<style scoped>
.work, .timer-panel { margin: 18rpx -8rpx; border-radius: 34rpx; word-break: break-word; overflow-wrap: anywhere; box-sizing: border-box; }
.work { padding: 24rpx; background: #184c35; color: #fffefa; overflow: hidden; }
.work-body { position: relative; display: flex; align-items: center; min-height: 282rpx; padding: 6rpx 6rpx 20rpx; }
.work-copy { position: relative; z-index: 1; width: 56%; }
.work-recipe, .estimate { color: #e4edd9; font-size: 14px; font-weight: 600; line-height: 1.45; }
.work-title { display: block; margin: 22rpx 0; font-size: 48rpx; line-height: 1.3; font-weight: 750; }
.work-title.long { font-size: 38rpx; }
.estimate { display: flex; gap: 12rpx; align-items: center; font-variant-numeric: tabular-nums; }
.clock { width: 28rpx; height: 28rpx; border-radius: 50%; border: 3rpx solid currentColor; position: relative; flex-shrink: 0; }
.hands { position: absolute; top: 5rpx; left: 12rpx; height: 9rpx; width: 7rpx; border-left: 3rpx solid currentColor; border-bottom: 3rpx solid currentColor; transform: skewY(20deg); }
.work-art { position: absolute; right: -24rpx; top: 50%; transform: translateY(-52%); width: 50%; height: 320rpx; pointer-events: none; }
.work-notes, .timer-notes, .due-message { display: block; margin: 0 0 18rpx; line-height: 1.5; font-size: 28rpx; }
.work-notes { color: #e4edd9; }
.timer-panel { padding: 12rpx 24rpx 18rpx; border: 1px solid #a6b598; background: #fffefa; }
.timer-heading, .timer-line, .timer-detail { display: flex; gap: 14rpx; align-items: center; }
.timer-art { flex-shrink: 0; width: 164rpx; height: 124rpx; margin: -6rpx 0 0 -12rpx; }
.timer-recipe, .instruction { flex: 1; min-width: 0; font-size: 37rpx; line-height: 1.28; font-weight: 750; }
.badge { flex-shrink: 0; background: #e4edd9; color: #184c35; padding: 9rpx 16rpx; border-radius: 40rpx; font-size: 25rpx; font-weight: 650; }
.badge::before { content: ''; display: inline-block; width: 12rpx; height: 12rpx; background: currentColor; border-radius: 50%; margin-right: 10rpx; vertical-align: middle; }
.timer-line { padding: 8rpx 0 16rpx; border-bottom: 1px solid #e1e3d5; }
.digits { flex: 1; min-width: 0; font-variant-numeric: tabular-nums; font-size: 92rpx; line-height: 1.15; font-weight: 800; letter-spacing: -3rpx; }
.digits.wide { font-size: 67rpx; }
.extend { margin: 0; padding: 8rpx; min-height: 44px; width: 151rpx; flex-shrink: 0; background: #e4edd9; color: #184c35; font-size: 28rpx; font-weight: 700; border-radius: 18rpx; line-height: 1.3; display: flex; align-items: center; justify-content: center; }
.timer-detail { padding-top: 12rpx; }
.instruction { font-size: 28rpx; line-height: 1.45; font-weight: 550; }
.early-action { flex: 0 0 220rpx; }
.timer-notes { color: #586b5b; margin: 8rpx 0 0; }
.due { border-color: #bf4622; }
.due .digits, .due-message { color: #af391b; }
.due .badge { color: #fff; background: #af391b; }
.due-message { margin-top: 12rpx; }
</style>
