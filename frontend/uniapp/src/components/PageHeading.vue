<script setup>
import FoodArt from './FoodArt.vue'
defineProps({ title: String, hint: String, kind: String, label: String })
</script>

<template>
  <view class="row heading">
    <view class="grow">
      <text v-if="label" class="eyebrow">{{ label }}</text>
      <text class="title">{{ title }}</text>
      <text v-if="hint" class="subtitle">{{ hint }}</text>
    </view>
    <view class="heading-art"><FoodArt :kind="kind" /></view>
  </view>
</template>

<style scoped>
.heading { margin: 0 0 24rpx; }
.heading-art { flex: none; width: 192rpx; height: 174rpx; }
</style>
