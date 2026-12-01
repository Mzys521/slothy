<script setup lang="ts">
// Sidebar wordmark follows the active color scheme. / 侧边栏文字标识随主题切换。
import { brandAsset } from './brand'
</script>

<template>
  <span class="brand-wordmark">
    <img class="wordmark-image wordmark-dark" :src="brandAsset('wordmark-dark.png')" alt="slothy">
    <img class="wordmark-image wordmark-light" :src="brandAsset('wordmark-light.png')" alt="slothy">
  </span>
</template>
