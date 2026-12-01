<script setup lang="ts">
import { ref } from 'vue'
import { X } from 'lucide-vue-next'
import { readLocal, writeLocal } from '../preferences'

defineProps<{ title: string; closeLabel: string }>()
const emit = defineEmits<{ close: [] }>()
const panelWidth = ref(Number(readLocal('adaptive.contextPanelWidth', 480)))
let drag: { pointerId: number; x: number; width: number } | undefined

function startResize(event: PointerEvent) {
  if (event.button !== 0) return
  event.preventDefault()
  const handle = event.currentTarget as HTMLElement
  handle.setPointerCapture(event.pointerId)
  const width = handle.parentElement?.getBoundingClientRect().width ?? panelWidth.value
  drag = { pointerId: event.pointerId, x: event.clientX, width }
}

function resize(event: PointerEvent) {
  if (drag?.pointerId !== event.pointerId) return
  panelWidth.value = Math.min(560, Math.max(260, drag.width + drag.x - event.clientX))
}

function finishResize(event: PointerEvent) {
  if (drag?.pointerId !== event.pointerId) return
  drag = undefined
  writeLocal('adaptive.contextPanelWidth', panelWidth.value)
}
</script>

<template>
  <aside class="context-monitor disclosure-surface disclosure-inset" :style="{ flexBasis: panelWidth + 'px', '--panel-width': panelWidth + 'px' }" :aria-label="title">
    <div class="panel-resize-handle" aria-hidden="true" @pointerdown="startResize"
      @pointermove="resize" @pointerup="finishResize" @lostpointercapture="finishResize"></div>
    <header class="monitor-header">
      <h2>{{ title }}</h2>
      <div class="monitor-header-actions">
        <slot name="actions" />
        <button type="button" class="chat-icon" :aria-label="closeLabel" :title="closeLabel" @click="emit('close')"><X aria-hidden="true" /></button>
      </div>
    </header>
    <slot />
  </aside>
</template>
