/**
 * User preferences store: language, appearance, personalized-memory flag and localStorage helpers.
 *
 * 用户偏好存储：语言、外观、定制记忆开关以及 localStorage 助手。
 */

import { computed, reactive, ref, watch } from 'vue'
import {
  DEFAULT_FONT_SIZE, TYPE_SIZES, customPaletteTokens, normalizeFontName, normalizeFontSize,
  savedColorMode, savedCustomPalettes, savedFont, savedFontSize, savedPalette, type ColorScheme, type CustomPalettes,
} from './appearance'

/**
 * Reads and JSON-parses a localStorage entry.
 *
 * 读取并 JSON 解析一个 localStorage 条目。
 *
 * @typeParam T - Expected stored value type. / 期望的存储值类型。
 * @param key - Storage key. / 存储键。
 * @param fallback - Value returned when missing or unparsable. / 缺失或解析失败时返回的默认值。
 * @returns Parsed value or the fallback. / 解析结果或默认值。
 */
export function readLocal<T>(key: string, fallback: T): T {
  try {
    return JSON.parse(localStorage.getItem(key) ?? 'null') ?? fallback
  } catch {
    return fallback
  }
}

/**
 * Serializes a value into localStorage, ignoring quota or privacy-mode errors.
 *
 * 将值序列化写入 localStorage，忽略配额或隐私模式导致的错误。
 *
 * @param key - Storage key. / 存储键。
 * @param value - JSON-serializable value. / 可 JSON 序列化的值。
 */
export function writeLocal(key: string, value: unknown) {
  try {
    localStorage.setItem(key, JSON.stringify(value))
  } catch {
    // The current session still works when browser storage is unavailable.
    // 浏览器存储不可用时，当前会话仍可正常工作。
  }
}

const saved = readLocal<Partial<{
  mode: string
  palette: string
  customAccent: string
  customPalettes: CustomPalettes
  font: string
  customFont: string
  fontSize: number
  fontScale: number
  language: string
  personalizedMemory: boolean
  appearanceVersion: number
}>>('adaptive.preferences', {})
const appearanceVersion = 5
const previousTextColors = (saved.appearanceVersion ?? 0) < appearanceVersion
  ? readLocal<Partial<Record<ColorScheme, unknown>>>('adaptive.customPaletteTextColors', {})
  : undefined

// Reactive singleton; defaults to Chinese UI, dark mode and the accent palette.
// 响应式单例；默认中文界面、深色模式与强调色配色。
export const settings = reactive({
  language: saved.language ?? 'zh-CN',
  personalizedMemory: saved.personalizedMemory ?? readLocal('adaptive.useMemory', true),
  mode: savedColorMode(saved.appearanceVersion ? saved.mode : undefined),
  palette: savedPalette(saved.palette),
  customPalettes: savedCustomPalettes(saved.customPalettes, saved.customAccent, previousTextColors),
  font: savedFont(saved.font),
  customFont: normalizeFontName(saved.customFont) ?? '',
  fontSize: savedFontSize(saved.fontSize, saved.fontScale),
  appearanceVersion,
})

const media = typeof window === 'undefined' ? undefined : window.matchMedia?.('(prefers-color-scheme: dark)')
const systemDark = ref(media?.matches ?? true)
media?.addEventListener('change', event => { systemDark.value = event.matches })
export const appearanceScheme = computed(() => settings.mode === 'system'
  ? (systemDark.value ? 'dark' : 'light') : settings.mode)

/** Whether the UI currently renders Chinese copy. / 界面当前是否使用中文文案。 */
export const zh = computed(() => settings.language === 'zh-CN')
// Every string in the app goes through this helper; Chinese sources stay untouched.
// 应用内所有文案都经由该助手；中文源字符串保持不变。
/**
 * Picks the active-language string from a bilingual pair.
 *
 * 从双语对中挑出当前语言的字符串。
 *
 * @param english - English copy. / 英文文案。
 * @param chinese - Chinese copy. / 中文文案。
 * @returns The string for the active language. / 当前语言对应的字符串。
 */
export const t = (english: string, chinese: string) => zh.value ? chinese : english

// Mirror appearance and language onto the document root, and persist on every change.
// 将外观与语言同步到文档根节点，并在每次变化时持久化。
watch(settings, () => {
  const root = document.documentElement
  root.dataset.mode = settings.mode
  root.dataset.palette = settings.palette
  root.dataset.font = settings.font
  root.lang = settings.language
  const font = normalizeFontName(settings.customFont)
  root.style.setProperty('--custom-font', font ? JSON.stringify(font) : 'system-ui')
  const scale = (normalizeFontSize(settings.fontSize) ?? DEFAULT_FONT_SIZE) / DEFAULT_FONT_SIZE
  for (const [name, size] of Object.entries(TYPE_SIZES)) {
    root.style.setProperty(`--type-${name}`, `${Math.round(size * scale)}px`)
  }
  writeLocal('adaptive.preferences', settings)
}, { immediate: true })

watch(() => settings.customPalettes, palettes => {
  for (const [token, value] of Object.entries(customPaletteTokens(palettes))) {
    document.documentElement.style.setProperty(token, value)
  }
}, { deep: true, immediate: true })
