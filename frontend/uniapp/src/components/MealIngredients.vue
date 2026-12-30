<script setup>
import FoodArt from './FoodArt.vue'
import { onShow } from '@dcloudio/uni-app'
import { computed, ref, watch } from 'vue'
import { shoppingRows } from '../lib/meal.js'
import { storage, getAccount, getGlobal, setGlobal } from '../lib/storage.js'
const props = defineProps({ guest: Boolean, mealId: String, snapshots: { type: Object, default: () => ({}) } })
const expanded = ref(false)
const recipes = computed(() => Object.values(props.snapshots || {}))
const rows = computed(() => shoppingRows(recipes.value))
const checked = ref([])
const review = ref(false)
const owner = getAccount()
watch([() => props.mealId, rows], ([id, list]) => {
  const previous = props.guest ? getGlobal('guest:prepared', []) : id && owner && owner === getAccount() ? storage.get('prepared:' + id, []) : checked.value
  checked.value = previous.filter(key => list.some(row => row.key === key))
  review.value = previous.length !== checked.value.length || recipes.value.some(r => r.target_servings !== r.base_servings)
}, { immediate: true })
onShow(() => {
  if (props.guest) checked.value = getGlobal('guest:prepared', [])
})
function toggle(key) {
  if (!props.guest && (!props.mealId || !owner || owner !== getAccount())) return
  checked.value = checked.value.includes(key) ? checked.value.filter(k => k !== key) : [...checked.value, key]
  if (props.guest) setGlobal('guest:prepared', checked.value)
  else storage.set('prepared:' + props.mealId, checked.value)
}
</script>

<template>
  <view v-if="recipes.length" class="card">
    <view class="row list-heading" @click="expanded = !expanded">
      <view class="list-art"><FoodArt kind="basket" /></view>
      <view class="grow">
        <text class="caption">本餐食材清单</text>
        <text class="muted">{{ guest || mealId ? '已备好 ' + checked.length + ' / ' + rows.length + ' 项' : '共 ' + rows.length + ' 项 · 按本餐份量' }}</text>
      </view>
      <text class="link">{{ expanded ? '收起' : '展开' }}</text>
    </view>
    <template v-if="expanded">
      <text class="section">整餐汇总</text>
      <text v-if="review" class="muted">用量可能有变化，请复核备料勾选和分菜提示。</text>
      <view v-for="(row, i) in rows" :key="i" class="ingredient" :class="{ prepared: checked.includes(row.key) }" @click="toggle(row.key)">
        <view class="row"><text class="grow">{{ row.name }} · {{ row.quantity }} {{ row.unit }}</text>
          <text v-if="guest || mealId" class="chip" :class="{ active: checked.includes(row.key) }">{{ checked.includes(row.key) ? '✓ 已备好' : '待准备' }}</text>
        </view>
        <text class="muted">{{ row.sources.join('、') }}</text>
      </view>
      <text class="section">分菜明细</text>
      <view v-for="recipe in recipes" :key="recipe.recipe_id">
        <text class="section">{{ recipe.name }} · {{ recipe.target_servings }} 人份</text>
        <text class="muted">基准 {{ recipe.base_servings }} 人份，本餐用量已独立保存。</text>
        <view v-for="(ingredient, index) in recipe.ingredients" :key="index" class="ingredient">
          <view class="row"><text>{{ ingredient.name }}</text><text>{{ ingredient.quantity || '待确认' }} {{ ingredient.unit }}</text></view>
          <text v-for="warning in ingredient.warnings" :key="warning" class="muted">{{ warning }}</text>
        </view>
        <text v-for="warning in recipe.warnings" :key="warning" class="muted">{{ warning }}</text>
      </view>
    </template>
  </view>
</template>

<style scoped>
.list-heading { min-height: 44px; }
.list-art { width: 92rpx; height: 88rpx; }
.ingredient { padding: 16rpx 0; border-top: 1px solid #e6e9df; }
.prepared { color: #586b5b; }
.ingredient .chip { margin: 0; }
.ingredient .muted { margin-top: 6rpx; }
.muted { display: block; line-height: 1.6; }
</style>
