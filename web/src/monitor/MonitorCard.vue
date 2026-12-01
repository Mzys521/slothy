<script setup lang="ts">
defineProps<{ as?: 'section' | 'article' | 'li' }>()
</script>

<template>
  <component :is="as ?? 'section'" class="monitor-card">
    <slot />
  </component>
</template>
