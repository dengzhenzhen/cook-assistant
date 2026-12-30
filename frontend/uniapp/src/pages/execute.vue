<script setup>
import { ref, computed } from 'vue'
import { onShow, onHide, onUnload } from '@dcloudio/uni-app'
import { api, auth } from '../lib/client.js'
import { storage, getAccount } from '../lib/storage.js'
import TimerAlerts from "../components/TimerAlerts.vue"
import { deadline, dueAlerts, extendTimer, tick, startTask, completeTask, readyToStart, elapsed, finished, needsWatching, buildReplan, applyReplan, automatic, hasCountdown, executionStatus, upcoming } from '../lib/session.js'
import { uid, errorText, go, tab, toast } from '../utils.js'
import MealIngredients from '../components/MealIngredients.vue'
import MenuAssessment from '../components/MenuAssessment.vue'
import CookingProgress from '../components/CookingProgress.vue'
import CookingTask from '../components/CookingTask.vue'
import CookingQueue from '../components/CookingQueue.vue'
import FoodArt from '../components/FoodArt.vue'

import { completedMeal } from '../lib/meal.js'
const feedback = ref('')
const alerts = ref(null)
const finishedNames = ref('')
let account = null
function current(r) { return r === record.value && account && getAccount() === account }
const record = ref(null)
const now = ref(Date.now())
const message = ref('')
const conflict = ref(null)
const replanning = ref(false)
const advancing = ref(false)
const syncing = ref(false)
const restoring = ref(false)
const exiting = ref(false)
const visible = ref(false)
let timer = null
let lastSync = 0

const session = computed(() => record.value?.document || null)
const tasks = computed(() => session.value?.snapshot?.request?.tasks || [])
const running = computed(() => tasks.value.filter(t => session.value?.states?.[t.id]?.status === 'running').sort((a,b) => priority(a) - priority(b)))
function priority(task) {
  if (!hasCountdown(task)) return 0
  const left = deadline(session.value, task) - elapsed(session.value, new Date(now.value))
  if (left <= 0) return -2
  return automatic(session.value, task) ? 2 : 1
}
async function extend(id, minutes) {
  if (advancing.value || replanning.value || exiting.value || !visible.value || !current(record.value)) return
  if (!extendTimer(session.value, id, minutes)) { toast('当前计时无法延长'); return }
  finishedNames.value = ''
  save()
  await replan()
}
const upcomingRows = computed(() => session.value ? upcoming(session.value).map(row => ({ ...row, ready: ready(row.task_id), task: tasks.value.find(t => t.id === row.task_id) })).filter(row => row.task) : [])
const completed = computed(() => tasks.value.filter(t => session.value?.states?.[t.id]?.status === 'completed').length)
const activity = computed(() => session.value ? executionStatus(session.value, new Date(now.value)) : null)

function save() {
  if (!record.value || !current(record.value)) return
  record.value.mutation = uid()
  storage.set('active_session', JSON.parse(JSON.stringify(record.value)))
}

async function sync() {
  if (!session.value || syncing.value || conflict.value) return
  const local = record.value
  if (!current(local)) return
  syncing.value = true
  const pending = record.value.mutation
  try {
    if (pending) {
      const result = await api.syncSession(session.value, record.value.version || 0, pending)
      if (!current(local)) return
      record.value.version = result.version
      if (record.value.mutation === pending) record.value.mutation = null
      storage.set('active_session', JSON.parse(JSON.stringify(record.value)))
    } else if (record.value.version) {
      const remote = await api.getSession(session.value.id)
      if (!current(local)) return
      if (remote.version > record.value.version && !record.value.mutation) {
        record.value = { document: remote.document, version: remote.version, mutation: null }
        storage.set('active_session', JSON.parse(JSON.stringify(record.value)))
      }
    }
    if (session.value?.status === 'exited') { retire(); return }
    message.value = '进度已同步'
  } catch (e) {
    if (!current(local)) return
    if (e.status === 409 && e.data?.detail?.document?.status === 'exited') {
      record.value = { document: e.data.detail.document, version: e.data.detail.version, mutation: null }
      retire(); return
    }
    if (e.status === 409) { conflict.value = e.conflict || e.data?.detail || {}; message.value = '云端进度已改变，本机进度已保留。' }
    else message.value = '进度已保存在本机，联网后可重试同步。'
  } finally { syncing.value = false }
}

async function replan() {
  if (!session.value || exiting.value || replanning.value || finished(session.value)) return
  const local = record.value
  if (!current(local)) return
  replanning.value = true
  try {
    const result = await api.recalculate(buildReplan(session.value))
    if (!current(local)) return
    applyReplan(session.value, result)
    save()
    await sync()
  } catch (e) {
    if (!current(local)) return
    session.value.needs_replan = true
    save()
    message.value = `重新排程失败，当前进度仍保留：${errorText(e)}`
  }
  finally { replanning.value = false }
}

async function update() {
  now.value = Date.now()
  if (!session.value || !visible.value || !current(record.value) || exiting.value) return
  const due = dueAlerts(session.value, new Date(now.value))
  if (due.length) {
    save()
    alerts.value?.notify()
    finishedNames.value = due.map(task => task.name).join('、')
    toast(finishedNames.value + ' 已到时')
  }
  if (advancing.value || replanning.value) return
  const changed = tick(session.value, new Date(now.value))
  if (changed) {
    advancing.value = true
    try {
      save()
      await sync()
      if (session.value && !finished(session.value)) await replan()
    } finally { advancing.value = false }
  }
  if (visible.value && now.value - lastSync > 10000) { lastSync = now.value; await sync() }
}

function beginTimer() { if (timer) clearInterval(timer); timer = setInterval(update, 1000) }
function stopTimer() { if (timer) clearInterval(timer); timer = null }
onShow(async () => {
  visible.value = true
  if (!auth.value) { go('login'); return }
  if (account !== getAccount()) {
    record.value = null
    finishedNames.value = ''
  }
  account = getAccount()
  conflict.value = null
  message.value = ''
  feedback.value = ''
  const saved = storage.get('active_session')
  if (!saved || saved.document.id !== session.value?.id || saved.mutation !== record.value?.mutation || saved.version !== record.value?.version) {
    record.value = saved
  }
  if (session.value?.status === 'exited') { retire(); return }
  if (session.value) {
    beginTimer()
    await update()
  }
})
function leave() {
  alerts.value?.release()
  visible.value = false
  stopTimer()
  if (session.value && !finished(session.value) && !session.value.paused) {
    session.value.paused = true
    save()
  }
}
onHide(leave)
onUnload(leave)

async function start(id) {
  if (!session.value || exiting.value || advancing.value || replanning.value) return
  advancing.value = true
  try {
    if (!startTask(session.value, id, new Date(), true)) return
    save(); await sync(); await replan()
  } finally { advancing.value = false }
}
async function complete(task) {
  if (exiting.value || advancing.value || replanning.value || !visible.value) return
  const state = session.value?.states?.[task.id]
  if (!state) return
  advancing.value = true
  try {
    if (!completeTask(session.value, task.id)) return
    save()
    await sync()
    await replan()
  } finally { advancing.value = false }
}
async function togglePause() {
  if (!session.value || exiting.value || advancing.value || replanning.value) return
  advancing.value = true
  try {
    session.value.paused = !session.value.paused
    save(); await sync()
    if (session.value && !session.value.paused) await replan()
  } finally { advancing.value = false }
}
async function restore() {
  restoring.value = true
  try {
    const owner = account
    const rows = await api.listSessions()
    if (owner !== getAccount() || !visible.value) return
    if (!rows.length) { toast('暂无云端会话'); return }
    const answer = await uni.showActionSheet({ itemList: rows.map(row => `${row.document?.started_at || row.session_id}`) })
    if (owner !== getAccount() || !visible.value) return
    const picked = rows[answer.tapIndex]
    if (!picked) return
    record.value = { document: picked.document, version: picked.version, mutation: null }
    conflict.value = null
    storage.set('active_session', JSON.parse(JSON.stringify(record.value)))
    beginTimer(); await update()
  } catch (e) { if (!String(e?.errMsg || '').includes('cancel')) toast(errorText(e)) }
  finally { restoring.value = false }
}
async function resolveConflict(mode) {
  const local = record.value
  if (mode === 'cloud') {
    try {
      const remote = await api.getSession(session.value.id)
      if (!current(local)) return
      record.value = { document: remote.document, version: remote.version, mutation: null }
      storage.set('active_session', JSON.parse(JSON.stringify(record.value)))
      conflict.value = null; message.value = '已恢复云端进度'
    } catch (e) { toast(errorText(e)) }
  } else {
    record.value.document.id = uid()
    record.value.version = 0
    conflict.value = null
    save()
    await sync()
  }
}
async function finishAndExit() {
  if (!session.value || !current(record.value) || !finished(session.value)) return
  try {
    const meal = completedMeal(session.value, feedback.value)
    if (meal) storage.set('last_completed_meal', meal)
    storage.set(`history:${session.value.id}`, JSON.parse(JSON.stringify(record.value)))
    storage.remove('active_session')
    record.value = null
    stopTimer()
    tab('recipes')
  } catch (e) { toast(`保存进度失败：${errorText(e)}`) }
}
function retire() {
  stopTimer()
  if (record.value) storage.set(`history:${session.value.id}`, JSON.parse(JSON.stringify(record.value)))
  storage.remove('active_session')
  record.value = null
}
async function exitPlan() {
  if (!session.value || exiting.value || syncing.value || replanning.value || advancing.value) return
  const local = record.value
  exiting.value = true
  stopTimer()
  try {
    // A plan may not have reached the server yet (e.g. created while offline).
    if (!record.value.version) await sync()
    if (!session.value || !current(local)) return
    if (!record.value.version) throw new Error('请联网同步计划后重试退出。')
    const result = await api.exitSession(session.value.id)
    if (!current(local)) return
    record.value = { document: result.document, version: result.version, mutation: null }
    retire()
    tab('recipes')
  } catch (e) {
    toast(`退出失败：${errorText(e)}`)
  } finally {
    exiting.value = false
    if (session.value && visible.value) beginTimer()
  }
}
function remaining(task) {
  const state = session.value?.states?.[task.id]
  return state ? deadline(session.value, task) - elapsed(session.value, new Date(now.value)) : 0
}
function ready(id) { return session.value && readyToStart(session.value, id, new Date(now.value), true) }
function recipeName(task) { return session.value?.snapshot?.recipes?.[task.recipe_id] || '' }
</script>

<template>
  <view class="page">
    <view v-if="!session" class="card"><text class="subtitle">本机没有正在执行的计划。</text><button class="secondary" :disabled="restoring" @click="restore">恢复云端会话</button><button class="secondary" @click="go('timeline')">查看上次计划</button></view>
    <template v-else>
      <CookingProgress :completed="completed" :total="tasks.length" :paused="session.paused"
        :disabled="advancing || replanning || exiting" @pause="togglePause" />
      <view v-if="finishedNames" class="row" @click="finishedNames = ''">
        <text class="error">{{ finishedNames }} 已到时，请检查</text><text class="chip">知道了</text>
      </view>
      <text v-if="session.needs_replan" class="error">进度已保留，预计时间待更新。联网后请重新安排剩余步骤。</text>
      <text v-if="needsWatching(session)" class="watch-note">明火或手动步骤进行中，请留意锅灶。</text>
      <view v-if="conflict" class="card"><text class="error">{{ message }}</text><button class="secondary" @click="resolveConflict('cloud')">恢复云端进度</button><button class="secondary" @click="resolveConflict('separate')">保留本机为独立会话</button></view>
      <text v-else-if="message && message !== '进度已同步'" class="subtitle">{{ message }}</text>
      <view v-if="finished(session)" class="card">
        <view class="finish-art"><FoodArt kind="rice" /></view>
        <text class="section">开饭啦！</text><text class="subtitle">全部步骤已完成。</text><text class="muted">这餐的节奏如何？（可跳过）</text>
        <text v-for="choice in ['时间合适','太赶','太慢']" :key="choice" class="chip" :class="{active: feedback === choice}" @click="feedback = feedback === choice ? '' : choice">{{ choice }}</text>
        <button class="primary" @click="finishAndExit">完成并返回菜谱</button></view>
      <template v-else>
        <view v-if="activity.description && !session.paused && !running.length" class="status">
          <text class="caption">{{ activity.title }}</text>
          <text class="subtitle">{{ activity.description }}</text>
        </view>
        <CookingTask v-for="task in running" :key="task.id" :task="task" :recipe="recipeName(task)"
          :left="remaining(task)" :automatic="automatic(session, task)" :disabled="!visible || exiting || advancing || replanning"
          @extend="extend(task.id, $event)" @complete="complete(task)" />
        <CookingQueue :rows="upcomingRows" :session="session" :disabled="exiting || advancing || replanning" @start="start" />
      </template>
      <MealIngredients :snapshots="session.snapshot.recipe_snapshots" :meal-id="session.snapshot.origin || session.id" />
      <MenuAssessment :assessment="session.snapshot.menu_assessment" />
      <template v-if="!finished(session)">
        <TimerAlerts ref="alerts" :enabled="visible" />
        <button class="secondary" :disabled="advancing || replanning" @click="replan">{{ replanning ? '正在重新安排…' : '重新安排剩余步骤' }}</button>
      </template>
      <text v-if="message === '进度已同步'" class="subtitle">{{ message }}</text>
      <button class="secondary" :disabled="exiting || advancing || syncing" @click="sync">立即同步进度</button>
      <button v-if="!finished(session)" class="danger exit-plan" :disabled="exiting || syncing || replanning || advancing" @click="exitPlan">{{ exiting ? '正在退出…' : '退出本次烹饪计划' }}</button>
      <text class="muted">小程序退到后台时不保证系统提醒；返回页面会根据实际时间恢复计时。</text>
    </template>
    <view v-if="advancing" class="busy-overlay"><view class="busy-card"><view class="spinner" /><text>正在同步进度并更新安排…</text></view></view>
  </view>
</template>

<style scoped>
.watch-note { color: #8b361d; font-size: 13px; display: block; }
.finish-art { width: 300rpx; height: 220rpx; margin: 0 auto; }
.status { margin: 18rpx 0; }
.exit-plan { margin: 24rpx 0; background: transparent; min-height: 44px; }
.busy-overlay { position: fixed; bottom: 8rpx; left: 0; right: 0; pointer-events: none; z-index: 99; display: flex; align-items: center; justify-content: center; background: rgba(38, 51, 40, .24); }
.busy-card { display: flex; align-items: center; gap: 20rpx; padding: 28rpx 34rpx; border-radius: 20rpx; background: #fffefa; color: #34573b; font-size: 27rpx; box-shadow: 0 12rpx 40rpx rgba(38, 51, 40, .14); }
.spinner { width: 34rpx; height: 34rpx; border: 5rpx solid #d9e4d3; border-top-color: #4e704d; border-radius: 50%; animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
</style>
