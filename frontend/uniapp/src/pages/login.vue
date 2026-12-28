<script setup>
import { ref } from 'vue'
import { onShow, onLoad } from '@dcloudio/uni-app'
import { loadGuest } from '../lib/guest.js'
import { api, auth } from '../lib/client.js'
import sample from '../lib/sample-meal.json'
import { errorText, tab, go } from '../utils.js'

const email = ref('')
const password = ref('')
const registering = ref(false)
const busy = ref(false)
const error = ref('')

const saveSample = ref(false)
const guest = ref(null)
let template = false
onLoad(options => { saveSample.value = options.saveSample === '1'; template = options.template === sample.template })
function proceed() {
  if (saveSample.value) uni.redirectTo({ url: '/pages/sample?saveSample=1' })
  else if (template) uni.redirectTo({ url: '/pages/sample?template=' + sample.template })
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
    <text class="eyebrow">开饭 · KAIFAN</text>
    <text class="title">{{ registering ? '创建开饭账号' : '欢迎回来' }}</text>
    <text class="subtitle">从想吃的一道菜开始，安排好每一步。</text>
    <text v-if="saveSample" class="subtitle">登录后可保存示例菜单。体验进度仅留在本机。</text>
    <button v-else-if="guest" class="primary" @click="go('guest')">{{ guest.mode === 'demo' ? '继续快速演示' : '继续跟着做饭' }}</button>
    <button v-else class="secondary" @click="go('timeline', '?template=' + sample.template)">看看两菜一汤怎么做</button>
    <view class="card form">
      <label class="field">邮箱<input v-model="email" class="input" type="text" placeholder="name@example.com" /></label>
      <label class="field">密码<input v-model="password" class="input" type="password" placeholder="至少 8 位" /></label>
      <text v-if="error" class="error">{{ error }}</text>
      <button class="primary" :disabled="busy" @click="submit">{{ busy ? '请稍候…' : registering ? '注册并登录' : '登录' }}</button>
      <button class="secondary" @click="registering = !registering">{{ registering ? '已有账号？去登录' : '没有账号？创建账号' }}</button>
    </view>
    <text class="muted">账号密码仅发送到你的开饭服务端。</text>
  </view>
</template>

<style scoped>
.login { padding-top: 100rpx; }
.eyebrow { color: #bc5634; letter-spacing: 4rpx; font-size: 24rpx; }
.form { margin-top: 50rpx; }
</style>
