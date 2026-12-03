<script lang="ts">
import type { Point } from './workbench'

const cardPositions = new Map<string, Point>()
</script>

<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { clampCard } from './workbench'

const props = withDefaults(defineProps<{
  title: string
  closeLabel: string
  storageKey: string
  width?: number
}>(), { width: 400 })
const emit = defineEmits<{ close: [] }>()
const card = ref<HTMLElement>()
const heading = ref<HTMLElement>()
const position = ref<Point>()
const drag = ref<{ pointer: number; start: Point; origin: Point }>()
let observer: ResizeObserver | undefined

function focusTitle() {
  heading.value?.focus({ preventScroll: true })
}

defineExpose({ focusTitle })

function place(preferred = cardPositions.get(props.storageKey)) {
  const element = card.value
  const parent = element?.parentElement
  if (!element || !parent) return
  const container = { width: parent.clientWidth, height: parent.clientHeight }
  const size = { width: element.offsetWidth, height: element.offsetHeight }
  position.value = clampCard(preferred ?? { x: container.width - size.width - 16, y: 16 }, container, size)
}

function startDrag(event: PointerEvent) {
  if (event.button !== 0 || drag.value || !position.value
    || (event.target instanceof Element && event.target.closest('button'))) return
  const handle = event.currentTarget as HTMLElement
  event.preventDefault()
  handle.setPointerCapture(event.pointerId)
  drag.value = {
    pointer: event.pointerId,
    start: { x: event.clientX, y: event.clientY },
    origin: position.value,
  }
}

function moveDrag(event: PointerEvent) {
  const motion = drag.value
  if (motion?.pointer !== event.pointerId) return
  place({
    x: motion.origin.x + event.clientX - motion.start.x,
    y: motion.origin.y + event.clientY - motion.start.y,
  })
  if (position.value) cardPositions.set(props.storageKey, position.value)
}

function finishDrag(event: PointerEvent) {
  if (drag.value?.pointer === event.pointerId) drag.value = undefined
}

onMounted(() => {
  const element = card.value
  if (!element?.parentElement) return
  place()
  observer = new ResizeObserver(() => place())
  observer.observe(element.parentElement)
  observer.observe(element)
  focusTitle()
})
onUnmounted(() => observer?.disconnect())
watch(() => props.storageKey, () => place())
</script>

<template>
  <article ref="card" class="floating-card" role="dialog" aria-modal="false" :aria-label="title"
    :class="{ positioned: position, dragging: drag }"
    :style="{ '--floating-card-width': width + 'px', translate: position ? position.x + 'px ' + position.y + 'px' : undefined }"
    @keydown.esc.stop.prevent="emit('close')">
    <header class="floating-handle" @pointerdown="startDrag" @pointermove="moveDrag"
      @pointerup="finishDrag" @pointercancel="finishDrag" @lostpointercapture="finishDrag">
      <h3 ref="heading" tabindex="-1">{{ title }}</h3>
      <button type="button" class="quiet-button" :aria-label="closeLabel" @click="emit('close')">×</button>
    </header>
    <div class="floating-content">
      <slot />
    </div>
  </article>
</template>

<style scoped>
.floating-card {
  position: absolute;
  inset: 16px 16px auto auto;
  display: flex;
  flex-direction: column;
  width: min(var(--floating-card-width), calc(100% - 24px));
  max-height: max(0px, calc(100% - 16px));
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: var(--radius-surface);
  background: var(--surface);
  color: var(--ink);
  box-shadow: 0 10px 28px color-mix(in srgb, var(--ink) 14%, transparent);
  pointer-events: auto;
}
.floating-card.positioned { inset: 0 auto auto 0; }
.floating-card.dragging { user-select: none; }
.floating-handle {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 10px 6px 14px;
  border-bottom: 1px solid var(--line);
  cursor: grab;
  touch-action: none;
}
.dragging .floating-handle { cursor: grabbing; }
.floating-handle h3 { margin: 0; font-size: var(--type-reading); overflow-wrap: anywhere; }
.floating-handle button { flex: none; width: 34px; height: 34px; padding: 0; font-size: 20px; }
.floating-content {
  min-height: 0;
  min-width: 0;
  overflow: auto;
  overscroll-behavior: contain;
  padding: 12px 14px 16px;
  overflow-wrap: anywhere;
}
.floating-content :deep(.markdown-text) { min-width: 0; max-width: 100%; line-height: 1.6; }
.floating-content :deep(.markdown-text pre) { max-width: 100%; overflow-x: auto; white-space: pre; }
@media (max-height: 600px) {
  .floating-handle { padding-block: 2px; }
  .floating-handle button { min-height: 32px; width: 32px; height: 32px; }
  .floating-content { padding-block: 8px 10px; }
}
@media (prefers-reduced-motion: reduce) {
  .floating-card, .floating-handle, .floating-handle button { transition: none; }
}
</style>
