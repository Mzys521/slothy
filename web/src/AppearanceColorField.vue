<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import ColorPicker from './ColorPicker.vue'
import { normalizeHexColor } from './appearance'
import { t } from './preferences'

defineProps<{ label: string }>()
const model = defineModel<string>({ required: true })
const open = defineModel<boolean>('open', { required: true })
const id = useId()
const pickerId = id + '-picker'
const draft = ref(model.value)
const invalid = ref(false)
const root = ref<HTMLElement>()
const swatchButton = ref<HTMLButtonElement>()
const popup = ref<HTMLElement>()

watch(model, value => { draft.value = value; invalid.value = false })

function setColor(value: string) {
  draft.value = value
  model.value = value
  invalid.value = false
}

function commit() {
  const color = normalizeHexColor(draft.value)
  invalid.value = !color
  if (color) setColor(color)
}

const pickerColor = computed({ get: () => model.value, set: setColor })

function dismissOutside(event: PointerEvent) {
  if (event.target instanceof Node && !root.value?.contains(event.target)) open.value = false
}

watch(open, (shown, _, onCleanup) => {
  if (!shown) return
  document.addEventListener('pointerdown', dismissOutside)
  onCleanup(() => document.removeEventListener('pointerdown', dismissOutside))
  void nextTick(() => popup.value?.scrollIntoView({ block: 'nearest' }))
})

function dismissOnBlur(event: FocusEvent) {
  if (open.value && event.relatedTarget instanceof Node && !root.value?.contains(event.relatedTarget)) open.value = false
}

function dismissOnEscape(event: KeyboardEvent) {
  if (!open.value) return
  event.preventDefault()
  event.stopPropagation()
  open.value = false
  swatchButton.value?.focus({ preventScroll: true })
}
</script>

<template>
  <div ref="root" class="appearance-color-field" @focusout="dismissOnBlur" @keydown.esc="dismissOnEscape">
    <label :for="id" class="color-field-label">{{ label }}</label>
    <div class="color-field-entry">
      <input :id="id" v-model="draft" class="color-field-hex" type="text" maxlength="7" spellcheck="false" autocomplete="off"
        :aria-invalid="invalid" :aria-describedby="invalid ? id + '-error' : undefined" :aria-controls="open ? pickerId : undefined"
        @click="open = true" @keydown.down.prevent="open = true" @change="commit" @keydown.enter.prevent="commit">
      <button ref="swatchButton" class="color-field-button" type="button" :aria-expanded="open" :aria-controls="open ? pickerId : undefined"
        :aria-label="t('Color picker for ', '调色盘 · ') + label" :title="t('Pick color', '选色')" @click="open = !open">
        <span class="color-field-swatch" :style="{ backgroundColor: model }" aria-hidden="true"></span>
      </button>
      <div v-if="open" :id="pickerId" ref="popup" class="color-picker-popup">
        <ColorPicker v-model="pickerColor" :label="label" />
      </div>
    </div>
    <p v-if="invalid" :id="id + '-error'" class="appearance-error" role="alert">{{ t('Enter a HEX color such as #60DD07.', '请输入 HEX 色值，例如 #60DD07。') }}</p>
  </div>
</template>

<style scoped>
.appearance-color-field { grid-template-columns: minmax(0, 1fr); gap: 5px; }
.color-field-entry { position: relative; min-width: 0; }
.color-field-entry .color-field-hex { display: block; padding-inline-end: 48px; }
.color-field-button {
  position: absolute;
  inset-block: 4px;
  inset-inline-end: 4px;
  display: grid;
  place-items: center;
  width: 34px;
  border-radius: var(--radius);
}
.color-field-button:is(:hover, [aria-expanded="true"]) { background: var(--accent-wash); }
.color-field-swatch { width: 21px; height: 21px; border: 1px solid var(--strong-line); border-radius: 50%; }
.color-picker-popup {
  position: absolute;
  z-index: 5;
  inset-block-start: calc(100% + 6px);
  inset-inline-end: 0;
  width: min(280px, 100%);
  max-height: min(280px, 72dvh);
  overflow: auto;
  border-radius: var(--disclosure-radius);
  box-shadow: 0 6px 20px color-mix(in srgb, var(--canvas) 42%, transparent);
}
</style>
