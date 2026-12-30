<script setup>
import FoodArt from '../components/FoodArt.vue'
import { ref } from 'vue'
import { timeline } from '../lib/timeline.js'
import { onShow, onLoad } from '@dcloudio/uni-app'
import { loadGuest } from '../lib/guest.js'
import { api, auth } from '../lib/client.js'
import sample from '../lib/sample-meal.json'
import { errorText, tab, go } from '../utils.js'

const demoDuration = timeline(sample).duration
const email = ref('')
const password = ref('')
const registering = ref(false)
const busy = ref(false)
const error = ref('')

const saveSample = ref(false)
const guest = ref(null)
const kitchenIntent = ref(false)
onLoad(options => { saveSample.value = options.saveSample === '1'; kitchenIntent.value = options.template === sample.template })
function proceed() {
  if (saveSample.value) uni.redirectTo({ url: '/pages/sample?saveSample=1' })
  else if (kitchenIntent.value) uni.redirectTo({ url: '/pages/sample?template=' + sample.template })
  else tab('recipes')
}
onShow(() => { guest.value = loadGuest(); if (auth.value) proceed() })

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (registering.value) await api.register(email.value.trim(), password.value)
    else await api.login(email.value.trim(), password.value)
    proceed()
  } catch (e) { error.value = errorText(e) }
  finally { busy.value = false }
}
</script>

<template>
  <view class="page login">
    <view v-if="!saveSample && !kitchenIntent" class="forest welcome">
      <view class="row introduction">
        <view class="grow">
          <text class="eyebrow">免登录体验</text>
          <text class="title">{{ guest ? '接着做饭吧' : '两菜一汤，' }}</text>
          <text v-if="!guest" class="title">{{ demoDuration }}开饭</text>
          <text class="subtitle">{{ guest ? '本机已保留上次进度' : '一人掌勺，三道菜一起上桌' }}</text>
        </view>
        <view class="basket"><FoodArt kind="basket" /></view>
      </view>
      <button v-if="guest" class="primary" @click="go('guest')">{{ guest.mode === 'demo' ? '继续快速演示' : '继续跟着做饭' }}</button>
      <button v-else class="primary" @click="go('timeline', '?template=' + sample.template)">看看两菜一汤怎么做</button>
    </view>
    <view v-else class="row intent">
      <view class="grow">
        <text class="title">{{ saveSample ? '保存两菜一汤' : '用我的厨房做' }}</text>
        <text class="subtitle">{{ saveSample ? '登录后可保存示例菜单。体验进度仅留在本机。' : '登录后，按你的厨房设备重新安排步骤。' }}</text>
      </view>
      <view class="intent-art"><FoodArt kind="book" /></view>
    </view>
    <view class="card form">
      <text class="section">{{ registering ? '创建开饭账号' : '欢迎回来' }}</text>
      <text class="muted">登录后保存菜谱，用自己的厨房安排做饭。</text>
      <label class="field">邮箱<input v-model="email" class="input" type="text" placeholder="name@example.com" /></label>
      <label class="field">密码<input v-model="password" class="input" type="password" placeholder="至少 8 位" @confirm="submit" /></label>
      <text v-if="error" class="error">{{ error }}</text>
      <button :class="saveSample || kitchenIntent || registering ? 'primary' : 'secondary'" :disabled="busy" @click="submit">{{ busy ? '请稍候…' : registering ? '注册并登录' : '登录' }}</button>
      <button class="text-action" @click="registering = !registering">{{ registering ? '已有账号？去登录' : '没有账号？创建账号' }}</button>
    </view>
    <text class="muted privacy">账号密码仅发送到你的开饭服务端。</text>
  </view>
</template>

<style scoped>
.welcome { padding: 30rpx; }
.introduction { gap: 0; min-height: 278rpx; }
.basket { width: 302rpx; height: 290rpx; margin: -14rpx -16rpx 0 -10rpx; }
.welcome .title { font-size: 50rpx; margin: 0; }
.welcome .eyebrow { margin-bottom: 16rpx; }
.welcome .subtitle { font-size: 13px; margin-top: 16rpx; }
.intent-art { width: 200rpx; height: 190rpx; }
.form { padding: 32rpx 30rpx 12rpx; margin-top: 30rpx; }
.form .section { margin: 0 0 6rpx; font-size: 40rpx; }
.privacy { text-align: center; display: block; }
</style>
