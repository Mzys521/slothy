<script setup lang="ts">
import { onBeforeUnmount, ref, useId, watch } from 'vue'
import { normalizeHexColor } from './appearance'
import { t } from './preferences'

defineProps<{ label: string }>()
const model = defineModel<string>({ required: true })
const plane = ref<HTMLElement>()
const hintId = useId()
let activePointer: number | undefined

type Hsv = { hue: number; saturation: number; brightness: number }

function fromHex(value: string): Hsv {
  const hex = normalizeHexColor(value) ?? '#000000'
  const red = parseInt(hex.slice(1, 3), 16) / 255
  const green = parseInt(hex.slice(3, 5), 16) / 255
  const blue = parseInt(hex.slice(5, 7), 16) / 255
  const brightness = Math.max(red, green, blue)
  const chroma = brightness - Math.min(red, green, blue)
  if (!chroma) return { hue: 0, saturation: 0, brightness }

  const sector = brightness === red ? (green - blue) / chroma
    : brightness === green ? (blue - red) / chroma + 2 : (red - green) / chroma + 4
  return { hue: (sector * 60 + 360) % 360, saturation: chroma / brightness, brightness }
}

function toHex({ hue, saturation, brightness }: Hsv) {
  // The RGB channels use the same HSV curve with offsets around the six hue sectors.
  function channel(offset: number) {
    const sector = (offset + hue / 60) % 6
    const level = brightness * (1 - saturation * Math.max(0, Math.min(sector, 4 - sector, 1)))
    return Math.round(level * 255).toString(16).padStart(2, '0')
  }

  return ('#' + channel(5) + channel(3) + channel(1)).toUpperCase()
}

const color = ref(fromHex(model.value))
watch(model, value => {
  if (normalizeHexColor(value) === toHex(color.value)) return
  const next = fromHex(value)
  color.value = next.saturation ? next : { ...next, hue: color.value.hue }
})

function applyColor(next: Hsv) {
  color.value = next
  model.value = toHex(next)
}

function fraction(value: number) {
  return Math.max(0, Math.min(1, value))
}

function pickFromPlane(event: PointerEvent) {
  const bounds = plane.value?.getBoundingClientRect()
  if (!bounds?.width || !bounds.height) return
  applyColor({
    ...color.value,
    saturation: fraction((event.clientX - bounds.left) / bounds.width),
    brightness: fraction(1 - (event.clientY - bounds.top) / bounds.height),
  })
}

function beginDrag(event: PointerEvent) {
  if (!plane.value || !event.isPrimary || event.button !== 0 || activePointer !== undefined) return
  activePointer = event.pointerId
  plane.value.setPointerCapture(event.pointerId)
  window.addEventListener('pointermove', drag, true)
  window.addEventListener('pointerup', finishDrag, true)
  window.addEventListener('pointercancel', finishDrag, true)
  window.addEventListener('blur', stopDrag)
  plane.value.focus({ preventScroll: true })
  pickFromPlane(event)
}

function drag(event: PointerEvent) {
  if (event.pointerId === activePointer) pickFromPlane(event)
}

function finishDrag(event: PointerEvent) {
  if (event.pointerId !== activePointer) return
  if (event.type === 'pointerup') pickFromPlane(event)
  stopDrag()
}

function stopDrag() {
  const pointer = activePointer
  if (pointer === undefined) return
  activePointer = undefined
  window.removeEventListener('pointermove', drag, true)
  window.removeEventListener('pointerup', finishDrag, true)
  window.removeEventListener('pointercancel', finishDrag, true)
  window.removeEventListener('blur', stopDrag)
  if (plane.value?.hasPointerCapture(pointer)) plane.value.releasePointerCapture(pointer)
}
onBeforeUnmount(stopDrag)

function adjustPlane(event: KeyboardEvent) {
  const next = { ...color.value }
  const step = event.shiftKey ? .1 : .01
  switch (event.key) {
    case 'ArrowLeft': next.saturation = fraction(next.saturation - step); break
    case 'ArrowRight': next.saturation = fraction(next.saturation + step); break
    case 'ArrowUp': next.brightness = fraction(next.brightness + step); break
    case 'ArrowDown': next.brightness = fraction(next.brightness - step); break
    default: return
  }
  event.preventDefault()
  applyColor(next)
}

function setHue(event: Event) {
  applyColor({ ...color.value, hue: (event.target as HTMLInputElement).valueAsNumber })
}
</script>

<template>
  <div class="color-picker disclosure-surface" role="group" :aria-label="label"
    :style="{ '--picker-hue': `hsl(${color.hue} 100% 50%)` }">
    <output class="color-picker-value" aria-live="off">{{ model }}</output>
    <div ref="plane" class="color-plane" tabindex="0" role="application" :aria-describedby="hintId"
      :aria-label="t('Saturation and brightness', '饱和度与明度')" @pointerdown="beginDrag" @keydown="adjustPlane">
      <span class="color-plane-marker" aria-hidden="true"
        :style="{ '--picker-x': color.saturation * 100 + '%', '--picker-y': (1 - color.brightness) * 100 + '%', backgroundColor: model }"></span>
    </div>
    <span :id="hintId" class="sr-only">
      {{ t('Use left and right for saturation, up and down for brightness.', '左右方向键调节饱和度，上下方向键调节明度。') }}
    </span>
    <input class="color-hue" type="range" min="0" max="360" step="1" :value="color.hue"
      :aria-label="t('Hue', '色相')" :aria-valuetext="Math.round(color.hue) + '°'" @input="setHue">
  </div>
</template>

<style scoped>
.color-picker {
  --hue-spectrum: linear-gradient(90deg in srgb, red, yellow, lime, cyan, blue, magenta, red);
  display: grid;
  gap: 7px;
  padding: 10px;
}
.color-picker-value { padding: 2px 3px; font: var(--type-sm)/1.4 var(--mono); }
.color-plane {
  position: relative;
  inline-size: 100%;
  min-block-size: 112px;
  max-block-size: 184px;
  aspect-ratio: 1.4;
  border-radius: var(--radius);
  background: linear-gradient(to top, black, transparent), linear-gradient(to right, white, transparent), var(--picker-hue);
  cursor: crosshair;
  touch-action: none;
  user-select: none;
}
.color-plane-marker {
  position: absolute;
  left: clamp(8px, var(--picker-x), calc(100% - 8px));
  top: clamp(8px, var(--picker-y), calc(100% - 8px));
  width: 16px;
  height: 16px;
  border: 2px solid white;
  border-radius: 50%;
  box-shadow: 0 0 0 1px black;
  transform: translate(-50%, -50%);
  pointer-events: none;
}
.color-hue {
  appearance: none;
  width: 100%;
  height: 25px;
  margin: 0;
  border-radius: var(--radius);
  background: transparent;
  cursor: ew-resize;
}
.color-hue::-webkit-slider-runnable-track { height: 13px; border-radius: var(--radius); background: var(--hue-spectrum); }
.color-hue::-webkit-slider-thumb {
  appearance: none;
  width: 19px;
  height: 19px;
  margin-top: -3px;
  border: 2px solid white;
  border-radius: 50%;
  background: var(--picker-hue);
  box-shadow: 0 0 0 1px black;
}
.color-hue::-moz-range-track { height: 13px; border-radius: var(--radius); background: var(--hue-spectrum); }
.color-hue::-moz-range-thumb {
  width: 15px;
  height: 15px;
  border: 2px solid white;
  border-radius: 50%;
  background: var(--picker-hue);
  box-shadow: 0 0 0 1px black;
}
</style>
