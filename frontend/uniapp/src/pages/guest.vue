<script setup>
import { computed, ref } from 'vue'
import { onShow, onHide, onUnload } from '@dcloudio/uni-app'
import { advanceGuest, guestTime, loadGuest, saveGuest, startGuest } from '../lib/guest.js'
import { completeTask, deadline, elapsed, extendTimer, finished, hasCountdown, needsWatching, readyToStart, startTask, upcoming } from '../lib/session.js'
import { getAccount } from '../lib/storage.js'
import { formatSeconds, go, tab, toast } from '../utils.js'
import HoldToComplete from '../components/HoldToComplete.vue'
import MealIngredients from '../components/MealIngredients.vue'
import TimerAlerts from '../components/TimerAlerts.vue'

const session = ref(null)
const visible = ref(false)
const time = ref(new Date())
const alerts = ref(null)
let timer
const demo = computed(() => session.value?.mode === 'demo')
const tasks = computed(() => session.value?.snapshot.request.tasks || [])
const done = computed(() => session.value && finished(session.value))
const count = computed(() => tasks.value.filter(task => session.value.states[task.id]?.status === 'completed').length)
const seconds = computed(() => elapsed(session.value, time.value))
const running = computed(() => tasks.value.filter(task => session.value.states[task.id]?.status === 'running')
  .sort((a, b) => Number(hasCountdown(b)) - Number(hasCountdown(a))))
const next = computed(() => upcoming(session.value))
const pendingTimer = computed(() => tasks.value.find(task => hasCountdown(task) && readyToStart(session.value, task.id, time.value, true)))
function left(task) { return deadline(session.value, task) - seconds.value }

function refresh(force = false) {
  // A final long press completes the task before this forced refresh.
  // Let advanceGuest persist that transition and clear the guest keys.
  if (!visible.value || !session.value || (done.value && !force)) return
  time.value = guestTime(session.value)
  const due = advanceGuest(session.value, time.value, force)
  if (due.length) {
    alerts.value?.notify()
    toast(due.map(task => task.name).join('、') + ' 已到时')
  }
  if (done.value) {
    clearInterval(timer)
    alerts.value?.release()
    uni.pageScrollTo({ scrollTop: 0 })
  }
}

function enter(value) {
  clearInterval(timer)
  session.value = value
  if (!value || finished(value)) return
  refresh(true)
  if (!done.value) timer = setInterval(refresh, demo.value ? 200 : 1000)
}
onShow(() => {
  visible.value = true
  enter(loadGuest() || (done.value ? session.value : null))
})
function leave() {
  if (!visible.value) return
  visible.value = false
  clearInterval(timer)
  alerts.value?.release()
  if (session.value && !done.value) {
    session.value.paused = true
    saveGuest(session.value)
  }
}
onHide(leave)
onUnload(leave)

function act(action) {
  if (!visible.value || !session.value || done.value) return
  const at = guestTime(session.value)
  if (action(session.value, at) === false) return
  refresh(true)
}
function complete(id) { act((value, at) => completeTask(value, id, at, false)) }
function begin(id) { act((value, at) => startTask(value, id, at, true)) }
function extend(id, minutes) { act((value, at) => extendTimer(value, id, minutes, at)) }
function pause() { act(value => { value.paused = !value.paused }) }
function back() { uni.navigateBack({ fail: () => tab('recipes') }) }
async function abandon() {
  const value = session.value
  const result = await uni.showModal({ title: '放弃本次体验？', content: '将清除本机体验进度和备料勾选。返回上一页即可保留进度。' })
  if (!result.confirm || !visible.value || value !== session.value || done.value) return
  value.status = 'exited'
  saveGuest(value)
  session.value = null
  back()
}
function saveMenu() { go(getAccount() ? 'sample' : 'login', '?saveSample=1') }
</script>

<template>
  <view class="page">
    <view v-if="!session" class="card">暂无体验进度<button class="secondary" @click="back">返回示例</button></view>
    <template v-else>
      <view v-if="demo" class="banner">24 倍速自动演示 · 不可用于真实做饭</view>
      <text v-else class="subtitle">真实时间 · 仅保存在本机 · 每步需长按确认</text>
      <template v-if="done">
        <text class="title">{{ demo ? '演示结束' : '两菜一汤做好了' }}</text>
        <button class="primary" @click="saveMenu">登录并保存菜单</button>
        <button class="secondary" @click="enter(startGuest(session.mode))">再来一次</button>
        <button class="secondary" @click="back">返回示例</button>
      </template>
      <template v-else>
        <view class="row">
          <text>已完成 {{ count }} / {{ tasks.length }} 步</text>
          <text class="chip" @click="pause">{{ session.paused ? '恢复安排新步骤' : '暂停安排新步骤' }}</text>
        </view>
        <text v-if="session.paused" class="error">计时仍在继续，已暂停安排新步骤。</text>
        <text v-if="needsWatching(session)" class="error">请留意正在使用的锅灶与厨具。</text>
        <view v-if="pendingTimer" class="card">
          <text class="action">{{ pendingTimer.name }}</text>
          <button class="primary" @click="begin(pendingTimer.id)">已转小火，开始计时</button>
        </view>
        <view v-for="task in running" :key="task.id" class="card">
          <text class="muted">{{ session.snapshot.recipes[task.recipe_id] }}</text>
          <text class="action">{{ task.name }}</text>
          <template v-if="hasCountdown(task)">
            <text :class="left(task) <= 0 ? 'error' : 'action'">{{ left(task) <= 0 ? '计时已到，请检查并确认' : '剩余 ' + formatSeconds(left(task)) }}</text>
            <view>
              <text class="chip" @click="extend(task.id, 1)">加 1 分钟</text>
              <text class="chip" @click="extend(task.id, 3)">加 3 分钟</text>
            </view>
          </template>
          <text v-else class="muted">{{ demo ? '演示剩余 ' + formatSeconds(left(task)) : '参考时长 ' + formatSeconds(task.duration_seconds) }}</text>
          <HoldToComplete :disabled="!visible" @complete="complete(task.id)" />
        </view>
        <text class="subtitle">时间按当前进度在本机调整。{{ demo ? '显示演示时间，演示 1 分钟相当于实际 2.5 秒。' : '计时结束后请检查火候再确认。' }}</text>
        <view v-if="next.length" class="card">
          <text class="action">接下来</text>
          <view v-for="row in next" :key="row.task_id" class="future">
            <text class="muted">{{ row.start_seconds <= seconds ? '待开始' : '约 ' + formatSeconds(row.start_seconds - seconds) + ' 后' }}</text>
            <text>{{ row.name }}</text>
          </view>
        </view>
        <MealIngredients guest :snapshots="session.snapshot.recipe_snapshots" />
        <TimerAlerts ref="alerts" guest :enabled="visible" />
        <button class="secondary" @click="back">保留进度并返回</button>
        <button class="secondary danger" @click="abandon">放弃本次体验</button>
      </template>
    </template>
  </view>
</template>

<style scoped>
.banner { position: sticky; top: var(--window-top, 0px); z-index: 5; padding: 22rpx; margin: 0 -10rpx 16rpx; text-align: center; background: #863015; color: white; border-radius: 14rpx; font-weight: 650; font-size: 28rpx; }
.action { display: block; margin: 12rpx 0; font-size: 34rpx; font-weight: 650; }
.future { display: flex; flex-direction: column; gap: 6rpx; margin-top: 18rpx; font-size: 27rpx; }
</style>
