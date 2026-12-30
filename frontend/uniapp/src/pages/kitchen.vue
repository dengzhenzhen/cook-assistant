<script setup>
import CountStepper from '../components/CountStepper.vue'
import PageHeading from '../components/PageHeading.vue'
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { api, auth } from '../lib/client.js'
import { storage } from '../lib/storage.js'
import { queueEdit, flushEdits, pendingEdits } from '../lib/outbox.js'
import { resourceNames, errorText, toast } from '../utils.js'

const kitchen = ref(null)
const busy = ref(false)
const error = ref('')
const base = ref(null)
const groups = [
  { title: '炉灶与锅具', keys: ['burner', 'wok', 'pot', 'steamer'] },
  { title: '厨房电器', keys: ['rice_cooker', 'oven', 'microwave', 'air_fryer'] },
  { title: '备菜与盛装', keys: ['board', 'knife', 'plate', 'bowl', 'large_bowl'] },
]

onShow(async () => {
  if (!auth.value) return
  kitchen.value = storage.get('kitchen')
  base.value = kitchen.value ? JSON.parse(JSON.stringify(kitchen.value)) : null
  try { const remote = await api.kitchen(); base.value = remote; kitchen.value = remote; storage.set('kitchen', remote); error.value = '' }
  catch (e) { error.value = errorText(e) }
  const pending = pendingEdits().find(row => row.kind === 'kitchen')
  if (pending) kitchen.value = JSON.parse(JSON.stringify(pending.document))
})

function adjust(key, delta) {
  const current = Number(kitchen.value.capacities[key] || 0)
  kitchen.value.capacities[key] = Math.max(0, Math.min(100, current + delta))
}

async function save() {
  if (busy.value) return
  busy.value = true
  try {
    kitchen.value.cook_count = Number(kitchen.value.cook_count)
    queueEdit('kitchen', base.value, JSON.parse(JSON.stringify(kitchen.value)))
    storage.set('kitchen', kitchen.value)
    try { await flushEdits() } catch (e) { toast(`已保存到本机，联网后再同步：${errorText(e)}`) }
    toast(pendingEdits().some(row => row.kind === 'kitchen') ? '厨房已保存到本机，等待同步' : '厨房已保存')
    uni.navigateBack()
  } catch (e) { error.value = errorText(e) }
  finally { busy.value = false }
}
</script>

<template>
  <view class="page with-dock">
    <PageHeading title="几个人下厨？" hint="按可用的厨具和人手安排并行步骤。" kind="pot" />
    <text v-if="error" class="error">{{ error }}</text>
    <template v-if="kitchen">
      <view class="card row">
        <view class="grow"><text class="caption">做饭人数</text><text class="muted">能同时动手的人</text></view>
        <CountStepper :value="Number(kitchen.cook_count)" label="做饭人数" @change="kitchen.cook_count = Number(kitchen.cook_count) + $event" />
      </view>
      <view v-for="group in groups" :key="group.title">
        <text class="section">{{ group.title }}</text>
        <view class="card tools">
          <view v-for="key in group.keys" :key="key" class="rule-row row">
            <text>{{ resourceNames[key] }}</text>
            <CountStepper :value="Number(kitchen.capacities[key] || 0)" :min="0" :max="100" :label="resourceNames[key]" @change="adjust(key, $event)" />
          </view>
        </view>
      </view>
      <view class="dock"><button class="primary" :disabled="busy" @click="save">{{ busy ? '正在保存…' : '保存厨房配置' }}</button></view>
    </template>
    <text v-else-if="!error" class="subtitle">正在读取厨房配置…</text>
  </view>
</template>

<style scoped>
.tools { padding-top: 0; padding-bottom: 0; }
.tools .rule-row { padding: 14rpx 0; }
</style>
