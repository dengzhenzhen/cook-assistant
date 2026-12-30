<script setup>
defineProps({ assessment: { type: Object, default: null } })
</script>

<template>
  <view v-if="assessment" class="card">
    <text class="caption">本餐时间与工作量</text>
    <view class="row estimates">
      <view class="grow"><text class="muted">预计总用时</text><text class="caption">{{ assessment.estimated_total_minutes }} 分钟</text></view>
      <view class="grow"><text class="muted">操作与看管</text><text class="caption">{{ assessment.estimated_work_minutes }} 人分钟</text></view>
    </view>
    <text class="muted">工作量按需要操作或看管的时长累计，多人同时下厨时可能与总用时不同。</text>
    <text v-for="warning in assessment.warnings" :key="warning" class="error">{{ warning }}</text>
    <text v-if="assessment.within_time_target && assessment.within_work_target" class="subtitle">当前基准排程在目标范围内，实际仍需核对份量、火力与熟度。</text>
  </view>
</template>

<style scoped>
.estimates { background: #eff3e6; padding: 18rpx 22rpx; border-radius: 20rpx; margin: 16rpx 0; }
.estimates .caption { color: #184c35; }
.subtitle { margin-top: 12rpx; }
</style>
