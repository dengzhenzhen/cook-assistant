<script setup>
import { computed } from 'vue'
import { scheduleChart } from '../lib/timeline.js'
import { dishArt } from '../lib/art.js'
import FoodArt from './FoodArt.vue'

const props = defineProps({ summary: { type: Object, required: true } })
const groups = computed(() => scheduleChart(props.summary.rows))
</script>

<template>
  <view class="card">
    <view class="row">
      <text class="caption">烹饪时间线</text>
      <view class="legend"><view class="dot" />操作<view class="dot waiting" />等待</view>
    </view>
    <view v-for="group in groups" :key="group.id" class="row schedule-line">
      <view class="row dish-label">
        <view class="dish-art"><FoodArt :kind="dishArt(group.name)" /></view>
        <text class="grow">{{ group.name }}</text>
      </view>
      <view class="grow">
        <view v-for="track in group.tracks" :key="track.id" class="track">
          <view v-for="bar in track.bars" :key="bar.id" class="bar" :class="{ waiting: bar.waiting }" :style="{ left: bar.left, width: bar.width }" />
        </view>
      </view>
    </view>
    <view class="row axis muted"><text>开工</text><text>{{ summary.duration }}</text></view>
    <text v-if="summary.parallel" class="subtitle detail">「{{ summary.parallel[0].name }}」和「{{ summary.parallel[1].name }}」可以同时进行。</text>
    <text v-else class="subtitle detail">按顺序逐步完成。</text>
  </view>
</template>

<style scoped>
.legend { display: flex; align-items: center; font-size: 13px; color: #586b5b; }
.dot { background: #266143; width: 22rpx; height: 22rpx; margin: 0 8rpx 0 22rpx; border-radius: 6rpx; }
.schedule-line { margin-top: 20rpx; }
.dish-label { width: 42%; gap: 8rpx; font-size: 14px; }
.dish-art { width: 76rpx; height: 68rpx; }
.track { position: relative; border-radius: 12rpx; height: 22rpx; background: #f1f0e7; overflow: hidden; margin: 6rpx 0; }
.bar { position: absolute; top: 0; bottom: 0; background: #266143; border-radius: 8rpx; min-width: 2px; }
.waiting { background: repeating-linear-gradient(120deg, #a4bd91 0, #a4bd91 3px, #dce9ca 3px, #dce9ca 6px); }
.axis { padding-left: calc(42% + 16rpx); margin-top: 6rpx; }
.detail { padding-top: 18rpx; margin-top: 12rpx; border-top: 1px solid #e1e3d5; }
</style>
