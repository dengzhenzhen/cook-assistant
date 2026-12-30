<script setup>
defineOptions({ options: { virtualHost: true } })
defineProps({ kind: { type: String, required: true } })
</script>

<template>
  <image class="food-art" :src="'/static/art/' + kind + '.png'" mode="aspectFit" aria-hidden="true" />
</template>

<style scoped>
.food-art { display: block; width: 100%; height: 100%; pointer-events: none; }
</style>
