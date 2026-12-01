/**
 * Theme preferences and colors derived from a user-selected base, accent and text color.
 * 外观偏好，以及由用户选择的底色、强调色和字体颜色生成的主题颜色。
 */

export const DEFAULT_ACCENT = '#60DD07'
const palettes = ['green', 'copper', 'neutral', 'slate', 'custom'] as const
const fonts = ['system', 'geist', 'serif', 'custom'] as const
export type ColorScheme = 'light' | 'dark'
export type ColorMode = ColorScheme | 'system'
export type FontChoice = typeof fonts[number]

export interface PaletteColors {
  background: string
  accent: string
  text?: string
}

export type CustomPalettes = Record<ColorScheme, PaletteColors>
export const DEFAULT_CUSTOM_PALETTES: CustomPalettes = {
  light: { background: '#F7F6F2', accent: DEFAULT_ACCENT },
  dark: { background: '#121212', accent: DEFAULT_ACCENT },
}
export const DEFAULT_FONT_SIZE = 14
export const MIN_FONT_SIZE = 12
export const MAX_FONT_SIZE = 22
export const TYPE_SIZES = { xs: 11, sm: 12, body: DEFAULT_FONT_SIZE, reading: 16, section: 18, title: 24, hero: 32 }

export function normalizeHexColor(value: unknown): string | undefined {
  if (typeof value !== 'string') return
  const hex = value.trim().replace(/^#/, '')
  if (/^[\da-f]{3}$/i.test(hex)) return '#' + [...hex].map(char => char + char).join('').toUpperCase()
  if (/^[\da-f]{6}$/i.test(hex)) return '#' + hex.toUpperCase()
}

export function savedPalette(value: unknown) {
  return palettes.find(palette => palette === value) ?? 'green'
}

export function savedFont(value: unknown): FontChoice {
  return fonts.find(font => font === value) ?? 'system'
}

export function savedColorMode(value: unknown): ColorMode {
  return value === 'light' || value === 'system' ? value : 'dark'
}

/** A literal CSS font family name, with no CSS or URL syntax. / 接受字体名称，限制可用字符。 */
export function normalizeFontName(value: unknown): string | undefined {
  if (typeof value !== 'string') return
  const name = value.trim()
  if (name.length <= 80 && /^[\p{L}\p{N}][\p{L}\p{M}\p{N} ._()'&+-]*$/u.test(name)) return name
}

export function normalizeFontSize(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isInteger(value) && value >= MIN_FONT_SIZE && value <= MAX_FONT_SIZE
    ? value : undefined
}

export function savedFontSize(size: unknown, scale: unknown) {
  const legacy = Number(scale)
  return normalizeFontSize(size) ?? ([0.9, 1, 1.15, 1.3].includes(legacy)
    ? Math.round(DEFAULT_FONT_SIZE * legacy) : DEFAULT_FONT_SIZE)
}

/** Migrate the former shared accent and separate text preferences into both schemes. / 迁移旧强调色及独立字体配色。 */
export function savedCustomPalettes(
  value: Partial<Record<ColorScheme, Partial<PaletteColors>>> | undefined,
  previousAccent: unknown,
  previousTextColors?: Partial<Record<ColorScheme, unknown>>,
): CustomPalettes {
  function colors(scheme: ColorScheme): PaletteColors {
    const defaults = DEFAULT_CUSTOM_PALETTES[scheme]
    const text = normalizeHexColor(value?.[scheme]?.text) ?? normalizeHexColor(previousTextColors?.[scheme])
    return {
      background: normalizeHexColor(value?.[scheme]?.background) ?? defaults.background,
      accent: normalizeHexColor(value?.[scheme]?.accent) ?? normalizeHexColor(previousAccent) ?? defaults.accent,
      ...(text ? { text } : {}),
    }
  }
  return { light: colors('light'), dark: colors('dark') }
}

const black = [0, 0, 0]
const white = [255, 255, 255]
const minimumContrast = 4.5

function rgb(hex: string) {
  return [1, 3, 5].map(index => parseInt(hex.slice(index, index + 2), 16))
}

function mix(color: number[], target: number[], weight: number) {
  return color.map((channel, index) => Math.round(channel * (1 - weight) + target[index]! * weight))
}

function luminance(color: number[]) {
  const linear = color.map(channel => {
    const srgb = channel / 255
    return srgb <= .04045 ? srgb / 12.92 : ((srgb + .055) / 1.055) ** 2.4
  })
  return linear[0]! * .2126 + linear[1]! * .7152 + linear[2]! * .0722
}

function contrast(a: number, b: number) {
  return (Math.max(a, b) + .05) / (Math.min(a, b) + .05)
}

function hex(color: number[]) {
  return '#' + color.map(channel => channel.toString(16).padStart(2, '0')).join('').toUpperCase()
}

function derivedPalette({ background, accent, text: chosenText }: PaletteColors) {
  const canvas = rgb(background)
  const highlight = rgb(accent)
  const canvasLight = luminance(canvas)
  const light = contrast(canvasLight, 0) >= contrast(canvasLight, 1)
  const endpoint = light ? black : white
  const endpointLight = light ? 0 : 1
  const readable = (background: number[]) => contrast(luminance(background), endpointLight) >= minimumContrast

  // Near mid-grey, limit how far a background can move toward the ink.
  // 底色接近中灰时，限制背景层和强调色底纹的混合幅度，保持文字可读。
  function layer(target: number[], maxPercent: number) {
    for (let percent = maxPercent; percent > 0; percent--) {
      const color = mix(canvas, target, percent / 100)
      if (readable(color)) return color
    }
    return canvas
  }
  const surface = layer(white, light ? 42 : 5)
  const neutral = layer(light ? black : white, light ? 4 : 10)
  const surfaces = [canvas, surface, neutral]
  let wash = 14
  while (wash > 0 && !surfaces.every(bg => readable(mix(bg, highlight, wash / 100)))) wash--
  const backgrounds = [...surfaces, ...surfaces.map(bg => mix(bg, highlight, wash / 100))].map(luminance)
  function ink(start: number[]) {
    for (let percent = 0; percent < 100; percent++) {
      const color = mix(start, endpoint, percent / 100)
      const value = luminance(color)
      if (backgrounds.every(bg => contrast(value, bg) >= minimumContrast)) return color
    }
    return endpoint
  }

  const defaultText = ink(rgb(light ? '#252520' : '#EDEDEB'))
  const text = chosenText ? ink(rgb(chosenText)) : defaultText
  return {
    canvas: background,
    surface: hex(surface),
    neutral: hex(neutral),
    line: hex(mix(surface, defaultText, .12)),
    'strong-line': hex(mix(surface, defaultText, .28)),
    ink: hex(text),
    muted: hex(ink(mix(canvas, text, .63))),
    accent,
    'accent-ink': hex(ink(highlight)),
    'accent-wash': 'color-mix(in srgb, ' + accent + ' ' + wash + '%, transparent)',
    danger: hex(ink(rgb('#B33F46'))),
    success: hex(ink(rgb('#346650'))),
    pending: hex(ink(rgb('#4E647D'))),
  }
}

/** Generates CSS variables for both schemes, including contrast-adjusted text roles. / 生成两套主题变量和可读的文字颜色。 */
export function customPaletteTokens(palettes: CustomPalettes) {
  const tokens: Record<string, string> = {}
  for (const scheme of ['light', 'dark'] as const) {
    for (const [role, color] of Object.entries(derivedPalette(palettes[scheme]))) {
      tokens['--custom-' + scheme + '-' + role] = color
    }
  }
  return tokens
}
