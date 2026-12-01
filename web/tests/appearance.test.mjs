import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import ts from 'typescript'
import { nextTick } from 'vue'

const moduleUrl = source => 'data:text/javascript;base64,' + Buffer.from(ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText).toString('base64')
const colorsUrl = moduleUrl(readFileSync(new URL('../src/appearance.ts', import.meta.url), 'utf8'))
const { DEFAULT_ACCENT, normalizeHexColor, normalizeFontName, normalizeFontSize,
  savedPalette, savedCustomPalettes, customPaletteTokens } = await import(colorsUrl)
let instance = 0
async function preferences(saved, dark = true, legacyTextColors) {
  const storage = new Map(saved ? [['adaptive.preferences', JSON.stringify(saved)]] : [])
  if (legacyTextColors) storage.set('adaptive.customPaletteTextColors', JSON.stringify(legacyTextColors))
  globalThis.localStorage = { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) }
  const tokens = new Map()
  const root = { dataset: {}, style: { setProperty: (key, value) => tokens.set(key, value) } }
  globalThis.document = { documentElement: root }
  const media = Object.assign(new EventTarget(), { matches: dark })
  globalThis.window = { matchMedia: () => media }
  let source = readFileSync(new URL('../src/preferences.ts', import.meta.url), 'utf8')
  source = source.replace("'vue'", JSON.stringify(import.meta.resolve('vue'))).replace("'./appearance'", JSON.stringify(colorsUrl))
  const store = await import(moduleUrl(source + '\n// instance ' + instance++))
  return { ...store, root, tokens, storage, media }
}

test('a clean installation uses #60DD07 and exposes every saved preset without overriding user choices', async () => {
  const fresh = await preferences()
  assert.equal(fresh.settings.palette, 'green')
  assert.equal(fresh.settings.customPalettes.dark.accent, DEFAULT_ACCENT)
  assert.equal(fresh.settings.customPalettes.light.accent, DEFAULT_ACCENT)
  assert.equal(fresh.root.dataset.palette, 'green')
  for (const palette of ['copper', 'neutral', 'slate', 'green', 'custom']) assert.equal(savedPalette(palette), palette)
  const migrated = await preferences({ appearanceVersion: 2, palette: 'copper', mode: 'light', font: 'serif', language: 'en' })
  assert.equal(migrated.settings.palette, 'copper')
  assert.equal(migrated.settings.mode, 'light')
  assert.equal(migrated.settings.font, 'serif')
  assert.equal(migrated.settings.language, 'en')
})

test('upgrades the saved accent and size, then retains both custom palettes and typography after reload', async () => {
  const state = await preferences({ appearanceVersion: 3, palette: 'custom', customAccent: '#A85423', fontScale: 1.15 })
  assert.equal(state.settings.customPalettes.light.accent, '#A85423')
  assert.equal(state.settings.customPalettes.dark.accent, '#A85423')
  assert.equal(state.settings.fontSize, 16)
  state.settings.customPalettes.light = { background: '#F3E0CF', accent: '#804522' }
  state.settings.customPalettes.dark = { background: '#1C3240', accent: '#A3B6C0' }
  state.settings.font = 'custom'
  state.settings.customFont = '微软雅黑'
  state.settings.fontSize = 19
  state.settings.language = 'en'
  await nextTick()
  assert.equal(state.tokens.get('--custom-dark-canvas'), '#1C3240')
  assert.equal(state.tokens.get('--custom-light-accent'), '#804522')
  assert.equal(state.tokens.get('--custom-font'), '"微软雅黑"')
  assert.equal(state.tokens.get('--type-body'), '19px')
  assert.equal(state.tokens.get('--type-reading'), '22px')
  assert.equal(state.root.lang, 'en')
  const restored = await preferences(JSON.parse(state.storage.get('adaptive.preferences')))
  assert.equal(restored.settings.palette, 'custom')
  assert.deepEqual(restored.settings.customPalettes, state.settings.customPalettes)
  assert.equal(restored.settings.font, 'custom')
  assert.equal(restored.settings.customFont, '微软雅黑')
  assert.equal(restored.settings.fontSize, 19)
})

test('system mode follows the OS without altering saved mode or palettes', async () => {
  const state = await preferences({ appearanceVersion: 4, mode: 'system' }, false)
  assert.equal(state.appearanceScheme.value, 'light')
  state.media.dispatchEvent(Object.assign(new Event('change'), { matches: true }))
  await nextTick()
  assert.equal(state.appearanceScheme.value, 'dark')
  assert.equal(state.root.dataset.mode, 'system')
  state.settings.mode = 'light'
  await nextTick()
  assert.equal(state.appearanceScheme.value, 'light')
  assert.equal(state.root.dataset.mode, 'light')
})

test('migrates both text colors into the global palette and does not restore legacy colors after reset', async () => {
  const legacy = { light: '#234', dark: '#ABCDEF' }
  const state = await preferences({ appearanceVersion: 4, palette: 'custom' }, true, legacy)
  assert.equal(state.settings.customPalettes.light.text, '#223344')
  assert.equal(state.tokens.get('--custom-light-ink'), '#223344')
  assert.equal(state.settings.customPalettes.dark.text, '#ABCDEF')
  assert.equal(state.tokens.get('--custom-dark-ink'), '#ABCDEF')

  state.settings.customPalettes.dark = { background: '#121212', accent: DEFAULT_ACCENT }
  await nextTick()
  const restored = await preferences(JSON.parse(state.storage.get('adaptive.preferences')), true, legacy)
  assert.equal(restored.settings.customPalettes.dark.text, undefined)
  assert.equal(restored.tokens.get('--custom-dark-ink'), '#EDEDEB')
  assert.equal(restored.tokens.get('--custom-light-ink'), '#223344')
})

test('invalid saved values fall back without treating colors or font names as raw CSS', async () => {
  for (const value of ['url(https://example.test)', '#12', '#12345678', '#12345Z', 'red;--ink:red', null]) {
    assert.equal(normalizeHexColor(value), undefined)
  }
  for (const value of ['url(https://example.test)', 'Arial";color:red', '</style>', '\\Helvetica', 'invalid\nfont', '']) {
    assert.equal(normalizeFontName(value), undefined)
  }
  for (const size of [NaN, -12, 12.5, 300, '14']) assert.equal(normalizeFontSize(size), undefined)
  assert.equal(normalizeHexColor(' #abc '), '#AABBCC')
  assert.equal(normalizeFontName('  Noto Sans CJK SC  '), 'Noto Sans CJK SC')
  const state = await preferences({ palette: 'retired', customPalettes: { light: { background: 'invalid' } },
    customAccent: 'invalid', fontSize: -1, customFont: 'Arial; color:red' })
  assert.equal(state.settings.palette, 'green')
  assert.equal(state.settings.customPalettes.light.background, '#F7F6F2')
  assert.equal(state.settings.customPalettes.dark.accent, DEFAULT_ACCENT)
  assert.equal(state.settings.fontSize, 14)
  assert.equal(state.tokens.get('--custom-font'), 'system-ui')
})

function rgb(hex) { return [1, 3, 5].map(index => parseInt(hex.slice(index, index + 2), 16)) }
function luminance(channels) {
  const linear = channels.map(channel => channel / 255 <= .04045 ? channel / 255 / 12.92 : ((channel / 255 + .055) / 1.055) ** 2.4)
  return .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2]
}
function contrast(a, b) { const first = luminance(a), second = luminance(b); return (Math.max(first, second) + .05) / (Math.min(first, second) + .05) }
test('preserves readable custom text hues and corrects low contrast without changing border colors', () => {
  const background = '#121212'
  const baseline = customPaletteTokens(savedCustomPalettes({ dark: { background } }))
  const readable = customPaletteTokens(savedCustomPalettes({ dark: { background, text: '#FFD6A6' } }))
  assert.equal(readable['--custom-dark-ink'], '#FFD6A6')
  assert.notEqual(readable['--custom-dark-muted'], baseline['--custom-dark-muted'])
  const lowContrast = customPaletteTokens(savedCustomPalettes({ dark: { background, text: background } }))
  assert.notEqual(lowContrast['--custom-dark-ink'], background)
  assert.ok(contrast(rgb(lowContrast['--custom-dark-ink']), rgb(background)) >= 4.5)
  assert.equal(lowContrast['--custom-dark-line'], baseline['--custom-dark-line'])
  assert.equal(readable['--custom-dark-strong-line'], baseline['--custom-dark-strong-line'])
})

test('derived text roles are readable over selected bases, surfaces and accent washes', () => {
  for (const background of ['#FFFFFF', '#121212', '#747474', '#757575', '#777777', '#9102BE', '#64EF49', '#F3E0CF']) {
    for (const accent of ['#FFFFFF', '#000000', '#60DD07', '#FF0000', '#0000FF', '#FFFF00', '#808080', '#F001F0']) {
      const tokens = customPaletteTokens(savedCustomPalettes({ light: { background, accent } }))
      const tint = Number(tokens['--custom-light-accent-wash'].match(/(\d+)%/)[1]) / 100
      assert.equal(tokens['--custom-light-canvas'], background)
      assert.equal(tokens['--custom-light-accent'], accent)
      for (const role of ['ink', 'muted', 'accent-ink', 'danger', 'success', 'pending']) {
        const ink = rgb(tokens['--custom-light-' + role])
        for (const name of ['canvas', 'surface', 'neutral']) {
          const base = rgb(tokens['--custom-light-' + name])
          const wash = base.map((channel, index) => Math.round(channel * (1 - tint) + rgb(accent)[index] * tint))
          assert.ok(contrast(ink, base) >= 4.5, [background, accent, role, name].join(' '))
          assert.ok(contrast(ink, wash) >= 4.5, [background, accent, role, name, 'wash'].join(' '))
        }
      }
    }
  }
})
