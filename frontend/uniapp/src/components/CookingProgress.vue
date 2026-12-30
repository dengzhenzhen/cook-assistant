<script setup>
defineProps({ completed: Number, total: Number, paused: Boolean, disabled: Boolean })
defineEmits(['pause'])
</script>

<template>
  <view class="progress-head">
    <view class="progress-line">
      <text class="progress-count">已完成 {{ completed }} / {{ total }} 步</text>
      <button v-if="completed < total" :disabled="disabled" class="pause" @click="$emit('pause')">
        <view :class="paused ? 'play-mark' : 'pause-mark'" />
        <text>{{ paused ? '恢复安排新步骤' : '暂停新步骤' }}</text>
      </button>
    </view>
    <view class="track"><view class="fill" :style="{ width: (total ? completed / total * 100 : 0) + '%' }" /></view>
    <text v-if="paused && completed < total" class="pause-note">已暂停安排新步骤，已启动的计时仍在继续。</text>
  </view>
</template>

<style scoped>
.progress-head { margin-bottom: 22rpx; color: #172f24; }
.progress-line { display: flex; align-items: center; justify-content: space-between; gap: 12rpx; }
.progress-count { font-size: 36rpx; line-height: 1.3; font-weight: 750; font-variant-numeric: tabular-nums; }
.pause { display: flex; align-items: center; justify-content: center; gap: 14rpx; flex-shrink: 0; padding: 0 20rpx; min-height: 44px; margin: 0; border-radius: 50rpx; border: 1px solid #184c35; color: #184c35; background: transparent; font-size: 14px; font-weight: 650; line-height: 1.3; }
.pause-mark { width: 7rpx; height: 22rpx; border-left: 6rpx solid currentColor; border-right: 6rpx solid currentColor; box-sizing: content-box; }
.play-mark { width: 0; height: 0; border-left: 18rpx solid currentColor; border-top: 12rpx solid transparent; border-bottom: 12rpx solid transparent; }
.track { height: 18rpx; margin-top: 14rpx; background: #d6dfc4; border-radius: 30rpx; overflow: hidden; }
.fill { height: 100%; background: #184c35; border-radius: inherit; transition: width .25s; }
.pause-note { margin-top: 14rpx; color: #8b361d; font-size: 14px; line-height: 1.5; display: block; }
</style>
