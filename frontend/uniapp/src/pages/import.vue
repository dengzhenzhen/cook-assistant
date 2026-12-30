<script setup>
import { ref } from 'vue'
import { onShow, onHide, onUnload } from '@dcloudio/uni-app'
import { api, auth } from '../lib/client.js'
import { storage } from '../lib/storage.js'
import PageHeading from '../components/PageHeading.vue'
import { errorText, go } from '../utils.js'

const text = ref('')
const jobId = ref('')
const status = ref('')
const busy = ref(false)
const error = ref('')
let timer = null
let polling = false

function stop() { if (timer) clearInterval(timer); timer = null }
async function poll() {
  if (!jobId.value || polling) return
  polling = true
  try {
    const job = await api.importJob(jobId.value)
    error.value = ''
    status.value = job.status
    if (job.status === 'completed') {
      stop()
      storage.set(`draft:${job.recipe.recipe_id}`, job.recipe)
      storage.remove('import_job')
      jobId.value = ''
      go('editor', `?id=${encodeURIComponent(job.recipe.recipe_id)}`)
    } else if (job.status === 'failed') {
      stop(); jobId.value = ''; storage.remove('import_job')
      error.value = job.error || '解析失败，请重试。'
    }
  } catch (e) { error.value = errorText(e); stop() }
  finally { polling = false }
}
function watch() { stop(); poll(); timer = setInterval(poll, 2000) }
onShow(() => { if (!auth.value) { go('login'); return }; jobId.value = storage.get('import_job') || ''; if (jobId.value) watch() })
onHide(stop)
onUnload(stop)

async function submit(image = false) {
  if (busy.value) return
  busy.value = true; error.value = ''
  try {
    let job
    if (image) {
      const choice = await uni.chooseImage({ count: 1, sizeType: ['compressed'], sourceType: ['album', 'camera'] })
      const imagePath = choice.tempFilePaths?.[0]
      if (!imagePath) return
      if (choice.tempFiles?.[0]?.size > 4 * 1024 * 1024) throw new Error('单张图片不能超过 4MB。')
      job = await api.importImage([imagePath])
    } else {
      if (!text.value.trim()) throw new Error('请输入菜名或菜谱文字。')
      job = await api.importText(text.value.trim())
    }
    jobId.value = job.job_id; status.value = job.status
    storage.set('import_job', jobId.value)
    watch()
  } catch (e) { error.value = errorText(e) }
  finally { busy.value = false }
}
</script>

<template>
  <view class="page">
    <PageHeading kind="book" title="收录一道拿手菜" hint="输入菜名、粘贴做法，或选一张菜谱图片。" />
    <view v-if="jobId" class="card">
      <text class="caption">{{ error ? '暂时无法获取进度' : status === 'pending' ? '正在排队…' : '正在整理食材和步骤…' }}</text>
      <text v-if="error" class="error">{{ error }}</text>
      <text v-else class="subtitle progress-note">解析完成后将打开草稿，请核对后再保存。</text>
      <button class="secondary" @click="poll">检查解析结果</button>
    </view>
    <template v-else>
      <view class="card">
        <view class="row">
          <text class="caption">菜名或菜谱文字</text>
          <text class="muted counter">{{ text.length }} / 20000</text>
        </view>
        <textarea v-model="text" class="textarea recipe-source" maxlength="20000" :cursor-spacing="24" placeholder="例如：番茄炒蛋。也可以粘贴食材、用量和完整做法。" />
        <text v-if="error" class="error">{{ error }}</text>
        <button class="primary" :disabled="busy" @click="submit(false)">{{ busy ? '正在提交…' : '解析文字菜谱' }}</button>
      </view>
      <view class="divider"><view class="rule" /><text class="muted">或从图片导入</text><view class="rule" /></view>
      <button class="secondary" :disabled="busy" @click="submit(true)">选择一张菜谱图片</button>
      <text class="muted image-note">可拍照或从相册选择，单张不超过 4 MB。</text>
    </template>
    <text class="subtitle review-note">AI 生成的是草稿。请核对食材、时长和步骤，确认后再保存。</text>
  </view>
</template>

<style scoped>
.counter { flex-shrink: 0; font-variant-numeric: tabular-nums; }
.recipe-source { margin-top: 22rpx; height: 350rpx; min-height: 150px; }
.divider { display: flex; align-items: center; gap: 24rpx; margin: 32rpx 0 20rpx; }
.rule { height: 1px; background: #d8dfcd; flex: 1; }
.image-note { display: block; text-align: center; margin-top: 14rpx; }
.progress-note { margin-top: 12rpx; }
.review-note { margin-top: 34rpx; }
</style>
