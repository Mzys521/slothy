<script setup lang="ts">
import { computed, nextTick, onMounted, ref, useId, watch } from 'vue'
import { Check, ChevronDown } from 'lucide-vue-next'
import {
  MAX_FONT_SIZE, MIN_FONT_SIZE, normalizeFontName, normalizeFontSize, type ColorMode,
} from './appearance'
import { settings, t } from './preferences'
import CustomPaletteSettings from './CustomPaletteSettings.vue'
import MarkdownText from './MarkdownText.vue'

const modes: { id: ColorMode; en: string; zh: string }[] = [
  { id: 'system', en: 'System', zh: '跟随系统' },
  { id: 'light', en: 'Light', zh: '浅色' },
  { id: 'dark', en: 'Dark', zh: '深色' },
]
const palettes = [
  { id: 'green', en: 'Slothy green', zh: '思洛绿' },
  { id: 'copper', en: 'Copper', zh: '铜色' },
  { id: 'neutral', en: 'Neutral', zh: '中性灰' },
  { id: 'slate', en: 'Slate blue', zh: '石板蓝' },
  { id: 'custom', en: 'Custom', zh: '自定义' },
]
const fontPresets = [
  { id: 'system', en: 'System Sans', zh: '系统无衬线' },
  { id: 'geist', en: 'Geist', zh: 'Geist' },
  { id: 'serif', en: 'Serif', zh: '衬线字体' },
] as const
type PresetFont = typeof fontPresets[number]['id']

const systemFonts = ref<string[]>([])
const readingFonts = ref(false)
const fontReadError = ref(false)
const fontPickerOpen = ref(false)
const fontFilter = ref('')
const fontPicker = ref<HTMLElement>()
const fontTrigger = ref<HTMLButtonElement>()
const fontPanel = ref<HTMLElement>()
const fontPanelId = useId() + '-font-options'
const selectedFontLabel = computed(() => {
  if (settings.font === 'custom' && settings.customFont) return settings.customFont
  const preset = fontPresets.find(item => item.id === settings.font) ?? fontPresets[0]
  return t(preset.en, preset.zh)
})
const filteredFonts = computed(() => {
  const query = fontFilter.value.trim().toLowerCase()
  return systemFonts.value.filter(family => family.toLowerCase().includes(query))
})

function dismissFontOutside(event: PointerEvent) {
  if (event.target instanceof Node && !fontPicker.value?.contains(event.target)) fontPickerOpen.value = false
}

watch(fontPickerOpen, (open, _, onCleanup) => {
  if (!open) return
  fontFilter.value = ''
  document.addEventListener('pointerdown', dismissFontOutside)
  onCleanup(() => document.removeEventListener('pointerdown', dismissFontOutside))
  void nextTick(() => fontPanel.value?.scrollIntoView({ block: 'nearest' }))
})

function closeFontPicker() {
  fontPickerOpen.value = false
  fontTrigger.value?.focus({ preventScroll: true })
}

function dismissFontOnBlur(event: FocusEvent) {
  if (event.relatedTarget instanceof Node && !fontPicker.value?.contains(event.relatedTarget)) fontPickerOpen.value = false
}

function dismissFontOnEscape(event: KeyboardEvent) {
  if (!fontPickerOpen.value) return
  event.stopPropagation()
  closeFontPicker()
}

function choosePresetFont(font: PresetFont) {
  settings.font = font
  closeFontPicker()
}

function chooseSystemFont(family: string) {
  settings.customFont = family
  settings.font = 'custom'
  closeFontPicker()
}

async function loadSystemFonts() {
  const desktop = window.desktop
  if (desktop?.platform !== 'win32' || !desktop.listSystemFonts || readingFonts.value) return
  readingFonts.value = true
  fontReadError.value = false
  try {
    const names = (await desktop.listSystemFonts()).map(normalizeFontName).filter((name): name is string => !!name)
    const compare = new Intl.Collator(t('en', 'zh-CN'), { sensitivity: 'base' }).compare
    systemFonts.value = [...new Set(names)].sort(compare)
    fontReadError.value = !systemFonts.value.length
  } catch {
    fontReadError.value = true
  } finally {
    readingFonts.value = false
  }
}
onMounted(loadSystemFonts)

function resizeFont(event: Event) {
  const size = normalizeFontSize((event.target as HTMLInputElement).valueAsNumber)
  if (size !== undefined) settings.fontSize = size
}

// Render the sample through the same sandbox as diagrams in a conversation.
// 示例使用与会话内图示相同的沙箱。
const diagram = computed(() => [
  '<svg xmlns="http://www.w3.org/2000/svg" id="appearance-preview-diagram" viewBox="0 0 320 78">',
  '<title>' + t('Diagram preview', '图示预览') + '</title>',
  '<rect x="5" y="12" width="138" height="54" rx="10" fill="#EEEDEA" stroke="#B4B4AE"/>',
  '<path d="M153 39h30m-8-7 8 7-8 7" fill="none" stroke="var(--preview-accent)" stroke-width="2"/>',
  '<rect x="194" y="12" width="121" height="54" rx="10" fill="#E8E9E5" stroke="#B4B4AE"/>',
  '<text x="74" y="40" fill="#F5F5F3" text-anchor="middle" dominant-baseline="middle"><tspan>' + t('Workspace', '工作区') + '</tspan></text>',
  '<text x="254" y="40" fill="#252520" text-anchor="middle" dominant-baseline="middle"><tspan>Slothy</tspan></text>',
  '</svg>',
].join('\n'))
</script>

<template>
  <div class="appearance-settings">
    <section class="appearance-preview" aria-labelledby="appearance-preview-title">
      <h2 id="appearance-preview-title">{{ t('Live preview', '实时预览') }}</h2>
      <div class="appearance-sample monitor-card">
        <strong>{{ t('Workspace', '工作区') }}</strong>
        <span class="appearance-sample-selected">{{ t('Selected', '已选中') }}</span>
        <p>{{ t('Slothy is ready to work with you.', 'Slothy 已就绪，可以开始协作。') }}</p>
        <MarkdownText :text="diagram" previews />
      </div>
    </section>

    <div class="appearance-controls">
      <section class="setting">
        <h2 id="appearance-mode-label">{{ t('Color mode', '颜色模式') }}</h2>
        <div class="segmented" role="group" aria-labelledby="appearance-mode-label">
          <button v-for="mode in modes" :key="mode.id" type="button" :aria-pressed="settings.mode === mode.id"
            @click="settings.mode = mode.id">{{ t(mode.en, mode.zh) }}</button>
        </div>
      </section>
      <section class="setting">
        <h2 id="palette-label">{{ t('Color palette', '配色') }}</h2>
        <div class="setting-control">
          <div class="palette-options" role="radiogroup" aria-labelledby="palette-label">
            <label v-for="palette in palettes" :key="palette.id" :class="{ 'palette-custom-option': palette.id === 'custom' }">
              <input v-model="settings.palette" type="radio" name="palette" :value="palette.id">
              {{ t(palette.en, palette.zh) }}
              <span class="swatch" :class="'swatch-' + palette.id" aria-hidden="true"></span>
            </label>
          </div>
          <div v-if="settings.palette === 'custom'" class="palette-disclosure disclosure-surface disclosure-inset">
            <CustomPaletteSettings />
          </div>
        </div>
      </section>
      <section class="setting">
        <h2 id="font-label">{{ t('Font', '字体') }}</h2>
        <div ref="fontPicker" class="setting-control appearance-font font-picker" @focusout="dismissFontOnBlur" @keydown.esc="dismissFontOnEscape">
          <button ref="fontTrigger" type="button" class="font-trigger" :aria-expanded="fontPickerOpen"
            :aria-controls="fontPickerOpen ? fontPanelId : undefined" aria-labelledby="font-label active-font-label"
            @click="fontPickerOpen = !fontPickerOpen">
            <span id="active-font-label">{{ selectedFontLabel }}</span><ChevronDown aria-hidden="true" />
          </button>
          <div v-if="fontPickerOpen" :id="fontPanelId" ref="fontPanel" class="font-picker-panel disclosure-surface">
            <div role="group" :aria-label="t('Preset fonts', '预设字体')">
              <button v-for="preset in fontPresets" :key="preset.id" type="button" class="font-option" :data-font-preset="preset.id"
                :aria-pressed="settings.font === preset.id" @click="choosePresetFont(preset.id)">
                <span>{{ t(preset.en, preset.zh) }}</span><Check v-if="settings.font === preset.id" aria-hidden="true" />
              </button>
            </div>
            <p v-if="readingFonts" class="font-list-status" role="status">{{ t('Reading system fonts…', '正在读取系统字体…') }}</p>
            <div v-else-if="fontReadError" class="font-list-status">
              <p role="status">{{ t('Could not read system fonts.', '未能读取系统字体。') }}</p>
              <button type="button" class="outline-button" @click="loadSystemFonts">{{ t('Retry', '重试') }}</button>
            </div>
            <template v-else-if="systemFonts.length">
              <input v-model="fontFilter" class="font-filter" type="search" :placeholder="t('Filter installed fonts', '筛选已安装字体')"
                :aria-label="t('Filter installed fonts', '筛选已安装字体')">
              <div class="font-options" role="group" :aria-label="t('Installed fonts', '系统已安装字体')">
                <button v-for="family in filteredFonts" :key="family" type="button" class="font-option" :data-font-family="family"
                  :aria-pressed="settings.font === 'custom' && settings.customFont === family" @click="chooseSystemFont(family)">
                  <span>{{ family }}</span><Check v-if="settings.font === 'custom' && settings.customFont === family" aria-hidden="true" />
                </button>
                <p v-if="!filteredFonts.length" class="font-list-status" role="status">{{ t('No matching fonts.', '没有匹配的字体。') }}</p>
              </div>
            </template>
          </div>
        </div>
      </section>
      <section class="setting">
        <h2 id="font-size-label">{{ t('Font size', '字号') }}</h2>
        <div class="setting-control appearance-font-size">
          <input id="appearance-font-size" type="range" :min="MIN_FONT_SIZE" :max="MAX_FONT_SIZE" :value="settings.fontSize"
            step="1" aria-labelledby="font-size-label" :aria-valuetext="settings.fontSize + ' px'" @input="resizeFont">
          <output for="appearance-font-size">{{ settings.fontSize }} px</output>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.palette-disclosure { margin-top: 12px; padding: 12px; }
.font-picker { position: relative; min-width: 0; }
.font-trigger, .font-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 7px 10px;
  border-radius: var(--radius);
  text-align: start;
}
.font-trigger { min-height: 42px; background: var(--neutral); }
.font-trigger span, .font-option span { min-width: 0; overflow-wrap: anywhere; }
.font-trigger svg, .font-option svg { width: 16px; height: 16px; }
.font-trigger[aria-expanded="true"] svg { transform: rotate(180deg); }
.font-picker-panel {
  position: absolute;
  z-index: 5;
  inset-block-start: calc(100% + 6px);
  inset-inline: 0;
  display: grid;
  gap: 6px;
  max-height: min(26rem, 65dvh);
  overflow: auto;
  padding: 8px;
}
.font-option { min-height: 36px; font-size: var(--type-sm); }
.font-option:hover { background: var(--neutral); }
.font-option[aria-pressed="true"] { color: var(--accent-ink); background: var(--accent-wash); }
.font-filter {
  min-width: 0;
  width: 100%;
  padding: 7px 10px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--canvas);
  font-size: var(--type-sm);
}
.font-options { max-height: min(15rem, 35dvh); overflow: auto; overscroll-behavior: contain; padding: 3px; }
.font-list-status { padding: 5px; color: var(--muted); font-size: var(--type-sm); }
</style>
