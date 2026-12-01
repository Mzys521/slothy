<script setup lang="ts">
import { ref } from 'vue'
import { Minus, Plus } from 'lucide-vue-next'
import { t } from './preferences'

defineProps<{ label: string; labelledBy: string; describedBy: string; unit: string; min: number; max: number; step: number }>()
const value = defineModel<number>({ required: true })
const input = ref<HTMLInputElement>()

function adjust(direction: -1 | 1) {
  const field = input.value
  if (!field) return
  if (direction === 1) field.stepUp()
  else field.stepDown()
  if (Number.isFinite(field.valueAsNumber)) value.value = field.valueAsNumber
}
</script>

<template>
  <div class="memory-number-control">
    <div class="memory-number-entry">
      <input ref="input" v-model.number="value" type="number" required :min="min" :max="max" :step="step"
        :aria-labelledby="labelledBy" :aria-describedby="describedBy">
      <button type="button" :aria-label="t('Decrease ' + label, '减少' + label)"
        :disabled="Number.isFinite(value) && value <= min" @click="adjust(-1)"><Minus aria-hidden="true" /></button>
      <button type="button" :aria-label="t('Increase ' + label, '增加' + label)"
        :disabled="Number.isFinite(value) && value >= max" @click="adjust(1)"><Plus aria-hidden="true" /></button>
    </div>
    <span v-if="unit" class="memory-number-unit">{{ unit }}</span>
  </div>
</template>

<style scoped>
.memory-number-control { display: flex; align-items: center; gap: 10px; min-inline-size: 0; }
.memory-number-entry { display: flex; flex: 1; align-items: center; gap: 4px; min-inline-size: 0; padding: 4px; border-radius: var(--radius); background: var(--neutral); }
input { flex: 1; width: 0; min-inline-size: 0; min-height: 34px; padding-inline: 8px 2px; border: 0; border-radius: var(--radius); background: transparent; color: var(--ink); font-variant-numeric: tabular-nums; appearance: textfield; }
input::-webkit-inner-spin-button, input::-webkit-outer-spin-button { margin: 0; appearance: none; }
button { display: grid; place-items: center; flex: none; width: 34px; height: 34px; border-radius: var(--radius); background: var(--surface); color: var(--muted); }
button:is(:hover, :active):not(:disabled) { background: var(--accent-wash); color: var(--accent-ink); }
svg { width: 15px; height: 15px; }
.memory-number-unit { color: var(--muted); font-size: var(--type-sm); overflow-wrap: anywhere; }
</style>
