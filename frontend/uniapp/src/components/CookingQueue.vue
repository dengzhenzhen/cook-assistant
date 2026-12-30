<script setup>
import { computed, ref } from 'vue'
import { dishArt } from '../lib/art.js'
import { formatSeconds } from '../utils.js'
import { hasCountdown } from '../lib/session.js'
import FoodArt from './FoodArt.vue'

const props = defineProps({ rows: Array, session: Object, seconds: Number, guest: Boolean, disabled: Boolean })
defineEmits(['start'])
const expanded = ref(false)
const details = computed(() => {
  const tasks = new Map(props.session.snapshot.request.tasks.map(task => [task.id, task]))
  return props.rows.map(row => {
    const task = tasks.get(row.task_id)
    const recipe = props.session.snapshot.recipes?.[task.recipe_id] || ''
    const time = props.guest ? (row.start_seconds <= props.seconds ? '待开始' : '约 ' + formatSeconds(row.start_seconds - props.seconds) + ' 后')
      : '计划 ' + formatSeconds(row.start_seconds)
    return { ...row, task, recipe, time }
  })
})
const previewRows = computed(() => details.value.filter((row, index) =>
  index === 0 || (!props.guest && row.ready && hasCountdown(row.task))))
const canExpand = computed(() => previewRows.value.length < details.value.length)
const shown = computed(() => expanded.value ? details.value : previewRows.value)
function toggle() {
  if (canExpand.value) expanded.value = !expanded.value
}
</script>

<template>
  <view v-if="details.length" class="queue">
    <view v-for="(row, index) in shown" :key="row.task_id" class="step">
      <view class="preview" @click="toggle">
        <view v-if="index === 0" class="art"><FoodArt :kind="dishArt(row.recipe || row.task.name)" /></view>
        <view class="copy">
          <text class="label">{{ index ? '接下来' : '下一步' }}{{ row.recipe ? ' · ' + row.recipe : '' }}</text>
          <text class="name">{{ row.task.name }}</text>
          <text class="label">{{ row.time }}</text>
        </view>
        <text v-if="index === 0 && canExpand" class="arrow">{{ expanded ? '⌃' : '›' }}</text>
      </view>
      <text v-if="row.task.notes" class="notes">{{ row.task.notes }}</text>
      <button v-if="!guest && row.ready" class="secondary" :disabled="disabled" @click="$emit('start', row.task_id)">{{ hasCountdown(row.task) ? '开始并计时' : '开始这一步' }}</button>
    </view>
    <button v-if="canExpand" class="toggle" @click="toggle">
      {{ expanded ? '收起后续步骤' : '查看全部待做步骤（' + details.length + '）' }}
    </button>
  </view>
</template>

<style scoped>
.queue { margin: 18rpx -8rpx; }
.step { border-radius: 30rpx; border: 1px solid #e1e3d5; background: #fffefa; padding: 16rpx 22rpx; margin-top: 12rpx; }
.preview { display: flex; align-items: center; gap: 18rpx; }
.art { width: 186rpx; height: 136rpx; flex-shrink: 0; margin-left: -10rpx; }
.copy { min-width: 0; flex: 1; }
.label, .notes { display: block; font-size: 26rpx; line-height: 1.45; color: #586b5b; }
.name { display: block; font-size: 33rpx; line-height: 1.35; font-weight: 700; margin: 6rpx 0; }
.arrow { font-size: 48rpx; color: #184c35; }
.toggle { min-height: 44px; padding: 8rpx; font-size: 28rpx; line-height: 1.4; background: transparent; display: flex; align-items: center; justify-content: center; margin: 8rpx auto 0; }
</style>
