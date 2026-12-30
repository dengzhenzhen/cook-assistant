<script setup>
defineProps({ value: Number, min: { type: Number, default: 1 }, max: { type: Number, default: 20 }, label: String, disabled: Boolean })
defineEmits(['change'])
</script>

<template>
  <view class="counter">
    <button class="step-button" :aria-label="'减少' + label" :disabled="disabled || value <= min" @click="$emit('change', -1)">−</button>
    <text class="count">{{ value }}</text>
    <button class="step-button" :aria-label="'增加' + label" :disabled="disabled || value >= max" @click="$emit('change', 1)">＋</button>
  </view>
</template>

<style scoped>
.counter { display: flex; align-items: center; }
.step-button { display: block; background: #e4edd9; margin: 0; padding: 0; width: 44px; height: 44px; line-height: 44px; border-radius: 50%; color: #184c35; font-size: 20px; }
.step-button[disabled] { background: #f3f4ed; color: #909b8e; }
.count { text-align: center; width: 44px; font-size: 18px; font-weight: 650; font-variant-numeric: tabular-nums; }
</style>
