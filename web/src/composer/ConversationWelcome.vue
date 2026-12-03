<script setup lang="ts">
import { brandAsset } from '../brand'

defineProps<{ title: string }>()
</script>

<template>
  <div class="welcome-identity">
    <img class="welcome-mark" :src="brandAsset('mark.png')" alt="">
    <h1>{{ title }}</h1>
  </div>
</template>
