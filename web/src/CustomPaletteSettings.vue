<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AppearanceColorField from './AppearanceColorField.vue'
import { customPaletteTokens, DEFAULT_CUSTOM_PALETTES } from './appearance'
import { appearanceScheme, settings, t } from './preferences'

const fields = [
  { key: 'background', en: 'Background', zh: '背景色' },
  { key: 'accent', en: 'Accent', zh: '强调色' },
  { key: 'text', en: 'Text color', zh: '字体颜色' },
] as const
type ColorKey = typeof fields[number]['key']

const palette = computed(() => settings.customPalettes[appearanceScheme.value])
const displayTextColor = computed(() => customPaletteTokens(settings.customPalettes)['--custom-' + appearanceScheme.value + '-ink']!)
const textColor = computed(() => palette.value.text ?? displayTextColor.value)
const activeField = ref<ColorKey>()
const revision = ref(0)
watch(appearanceScheme, () => { activeField.value = undefined })

function setOpen(key: ColorKey, shown: boolean) {
  if (shown) activeField.value = key
  else if (activeField.value === key) activeField.value = undefined
}

function setColor(key: ColorKey, hex: string) {
  palette.value[key] = hex
}

function resetColors() {
  const scheme = appearanceScheme.value
  settings.customPalettes[scheme] = { ...DEFAULT_CUSTOM_PALETTES[scheme] }
  activeField.value = undefined
  revision.value++
}
</script>

<template>
  <fieldset class="custom-palette-fields">
    <legend>{{ appearanceScheme === 'dark' ? t('Dark colors', '深色配色') : t('Light colors', '浅色配色') }}</legend>
    <AppearanceColorField v-for="field in fields" :key="appearanceScheme + '-' + revision + '-' + field.key"
      :label="t(field.en, field.zh)" :model-value="field.key === 'text' ? textColor : palette[field.key]" :open="activeField === field.key"
      @update:model-value="setColor(field.key, $event)" @update:open="setOpen(field.key, $event)" />
    <p v-if="displayTextColor !== textColor" class="text-color-contrast">
      {{ t('Adjusted for readable contrast', '为保证可读性，实际显示色为') }} <code>{{ displayTextColor }}</code>
    </p>
    <button type="button" class="text-link" @click="resetColors">{{ t('Reset these colors', '恢复当前配色默认值') }}</button>
  </fieldset>
</template>

<style scoped>
.custom-palette-fields { margin: 0; }
.text-color-contrast { color: var(--muted); font-size: var(--type-sm); }
</style>
