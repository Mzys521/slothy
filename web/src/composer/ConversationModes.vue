<script setup lang="ts">
import type { ChatMode } from '../chat'
import { t } from '../preferences'

defineProps<{ mode: ChatMode | 'tother' }>()
const emit = defineEmits<{ select: [mode: ChatMode | 'tother'] }>()
</script>

<template>
  <div class="chat-modes" role="group" :aria-label="t('Conversation mode', '对话模式')">
    <button type="button" :aria-pressed="mode === 'chat'" @click="emit('select', 'chat')">{{ t('Chat', '聊天') }}</button>
    <button type="button" :aria-pressed="mode === 'work'" @click="emit('select', 'work')">{{ t('Work', '工作') }}</button>
    <button type="button" :aria-pressed="mode === 'tother'" @click="emit('select', 'tother')">Tother</button>
  </div>
</template>
