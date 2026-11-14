<script setup>
import { ref, watch, onUnmounted } from 'vue'

const props = defineProps({ disabled: Boolean })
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
  <button class="primary hold-button" :disabled="disabled"
    @touchstart.stop.prevent="begin" @touchend.stop.prevent="cancel" @touchcancel="cancel"
    @mousedown.prevent="begin" @mouseup="cancel" @mouseleave="cancel" @contextmenu.prevent>
    <view class="hold-progress" :style="{ width: progress + '%' }" />
    <text class="hold-label">{{ progress > 0 ? '继续按住，松手取消' : '长按确认完成' }}</text>
  </button>
</template>

<style scoped>
.hold-button { position: relative; overflow: hidden; user-select: none; touch-action: none; }
.hold-progress { position: absolute; top: 0; bottom: 0; left: 0; background: rgba(255, 255, 255, 0.35); pointer-events: none; }
.hold-label { position: relative; z-index: 1; pointer-events: none; }
</style>
