<script setup>
import { ref, watch, onUnmounted } from 'vue'

const props = defineProps({ disabled: Boolean, early: Boolean })
const emit = defineEmits(['complete'])
const progress = ref(0)
let timer = null
let started = 0
let pressed = false
function cancel() {
  pressed = false
  clearInterval(timer)
  timer = null
  progress.value = 0
}
function begin() {
  if (props.disabled || pressed) return
  pressed = true
  started = Date.now()
  timer = setInterval(() => {
    progress.value = Math.min(100, (Date.now() - started) / 12)
    if (progress.value >= 100) {
      clearInterval(timer)
      timer = null
      emit('complete')
    }
  }, 20)
}
watch(() => props.disabled, value => { if (value) cancel() })
onUnmounted(cancel)
</script>

<template>
  <button class="primary hold-button" :class="{ early }" :disabled="disabled"
    @touchstart.stop.prevent="begin" @touchend.stop.prevent="cancel" @touchcancel="cancel"
    @mousedown.prevent="begin" @mouseup="cancel" @mouseleave="cancel" @contextmenu.prevent>
    <view class="hold-progress" :style="{ width: progress + '%' }" />
    <view v-if="!early && !progress" class="check"><view class="tick" /></view>
    <text class="hold-label">{{ progress > 0 ? '继续按住，松手取消' : early ? '长按提前结束' : '长按确认完成' }}</text>
  </button>
</template>

<style scoped>
.hold-button { position: relative; overflow: hidden; user-select: none; touch-action: none; display: flex; align-items: center; justify-content: center; gap: 16rpx; width: 100%; min-height: 44px; margin: 0; padding: 18rpx; box-sizing: border-box; background: #bf4622; border-radius: 28rpx; color: #fff; font-size: 38rpx; line-height: 1.35; font-weight: 750; }
.check { position: relative; width: 42rpx; height: 42rpx; border: 4rpx solid white; border-radius: 50%; box-sizing: border-box; pointer-events: none; }
.tick { position: absolute; top: 6rpx; left: 7rpx; width: 17rpx; height: 9rpx; border: solid white; border-width: 0 0 4rpx 4rpx; transform: rotate(-45deg); }
.hold-button.early { min-height: 44px; padding: 10rpx 12rpx; border-radius: 16rpx; background: #eef2e6; color: #184c35; font-size: 26rpx; font-weight: 650; }
.early .hold-progress { background: #c5d9b3; }
.hold-button[disabled] { opacity: .6; }
.hold-progress { position: absolute; top: 0; bottom: 0; left: 0; background: rgba(255, 255, 255, 0.35); pointer-events: none; }
.hold-label { position: relative; z-index: 1; pointer-events: none; }
</style>
