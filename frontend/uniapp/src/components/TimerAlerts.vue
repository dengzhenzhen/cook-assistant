<script setup>
import { ref, onUnmounted } from 'vue'
import { storage } from '../lib/storage.js'

const props = defineProps({ guest: Boolean, enabled: Boolean })
const vibrate = ref(props.guest ? false : storage.get('timer_vibrate', false))
const expanded = ref(false)
const sound = ref(false)
const awake = ref(false)
const hint = ref('')
let audio, lock
function beep() {
  try {
    // #ifdef H5
    audio ||= new window.AudioContext()
    // #endif
    // #ifdef MP-WEIXIN
    audio ||= wx.createWebAudioContext()
    // #endif
    if (!audio) throw new Error()
    audio.resume?.()?.catch?.(() => { hint.value = '声音不可用，请查看屏幕提示' })
    const oscillator = audio.createOscillator()
    oscillator.frequency.value = 790
    oscillator.connect(audio.destination)
    oscillator.start()
    oscillator.stop(audio.currentTime + 0.4)
  } catch {
    sound.value = false
    hint.value = '声音不可用，请查看屏幕提示'
  }
}
function buzz() {
  const fail = () => { hint.value = '振动不可用，请查看屏幕提示' }
  try {
    // #ifdef H5
    if (!navigator.vibrate?.(500)) fail()
    // #endif
    // #ifndef H5
    uni.vibrateLong({ fail })
    // #endif
  } catch { fail() }
}
function toggleVibrate(event) {
  vibrate.value = event.detail.value
  if (!props.guest) storage.set('timer_vibrate', vibrate.value)
  if (vibrate.value) buzz()
}
function toggleSound(event) {
  sound.value = event.detail.value
  if (sound.value) beep()
}
async function keep(on) {
  awake.value = on
  const fail = () => { awake.value = false; hint.value = '无法保持常亮，请检查设备设置' }
  try {
    // #ifdef H5
    if (!on) { await lock?.release(); return }
    const token = await navigator.wakeLock.request('screen')
    if (!awake.value || !props.enabled) { await token.release(); return }
    lock = token
    token.addEventListener('release', () => { if (lock === token) awake.value = false })
    // #endif
    // #ifndef H5
    uni.setKeepScreenOn({ keepScreenOn: on, fail })
    // #endif
  } catch { fail() }
}
function notify() {
  if (!props.enabled) return
  if (sound.value) beep()
  if (vibrate.value) buzz()
}
onUnmounted(() => { if (awake.value) keep(false); audio?.close?.() })
defineExpose({ notify, release() { if (awake.value) keep(false) } })
</script>
<template>
  <view class="card alerts">
    <view class="row alert-head" @click="expanded = !expanded">
      <text class="caption">前台提醒</text>
      <text class="muted">{{ expanded ? '收起' : '声音、振动与常亮 ›' }}</text>
    </view>
    <template v-if="expanded">
      <view class="row setting"><text>声音（开启试听）</text><switch color="#184c35" :checked="sound" @change="toggleSound" /></view>
      <view class="row setting"><text>振动</text><switch color="#184c35" :checked="vibrate" @change="toggleVibrate" /></view>
      <view class="row setting"><text>屏幕常亮</text><switch color="#184c35" :checked="awake" @change="keep($event.detail.value)" /></view>
    </template>
    <text v-if="hint" class="error">{{ hint }}</text>
    <text class="muted">离开页面后无法保证提醒，返回后请检查计时和常亮设置。</text>
  </view>
</template>

<style scoped>
.alerts { padding-top: 10rpx; }
.alert-head, .setting { min-height: 44px; }
.setting { padding: 8rpx 0; border-top: 1px solid #e1e3d5; font-size: 29rpx; }
</style>
