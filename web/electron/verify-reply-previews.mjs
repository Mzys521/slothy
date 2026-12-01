/** Real sandbox layout and theme regressions. / 真实沙箱的尺寸与主题回归。 */
import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createSmokeBackend, runSmoke } from './smoke.mjs'

const output = path.resolve(fileURLToPath(new URL('..', import.meta.url)), '../_internal/core-qa/parallel-preview')
await mkdir(output, { recursive: true })
const reply = [
  'HTML animation with scrollable content:', '```html',
  '<style>@keyframes grow{0%,100%{height:30px}50%{height:1800px}}#animated{animation:grow 1s linear infinite;background:#eee}</style>',
  '<main id="preview-html"><h2>Bounded animation</h2><div id="animated"></div><p id="tail">SCROLLABLE_END</p><button onclick="this.textContent=\'INTERACTION_OK\'">Interact</button></main>',
  '```', 'SVG follows the application theme:', '```svg',
  '<svg id="preview-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360">',
  '<style>.theme-label{fill:var(--preview-accent)}.scheme-panel{fill:light-dark(#ebece9,#222321)}</style>',
  '<defs><linearGradient id="paper"><stop id="stop-a" stop-color="#fff"/><stop id="stop-b" offset="1" stop-color="#f5f5f5"/></linearGradient><mask id="cutout"><rect id="mask-fill" width="640" height="360" fill="white"/></mask></defs>',
  '<rect id="background" width="640" height="360" fill="url(#paper)"/>',
  '<rect id="white" x="20" y="20" width="200" height="200" fill="white"/>',
  '<rect id="modern" x="240" y="20" width="160" height="200" style="fill:oklch(100% 0 0)!important"/>',
  '<rect id="accent" x="420" y="20" width="200" height="200" fill="#d94040"/>',
  '<path id="empty" d="M20 240 L620 240" fill="none" stroke="#111"/>',
  '<rect id="dark-panel" x="20" y="255" width="190" height="63" fill="#20211e"/>',
  '<rect id="scheme-panel" class="scheme-panel" x="240" y="255" width="190" height="63"/>',
  '<text x="36" y="290" fill="#f5f5f0"><tspan id="nested-label">Nested label</tspan></text>',
  '<text id="label" x="258" y="290" fill="#111" font-size="15">Fixed-size label</text>',
  '<text id="themed-label" x="440" y="290" class="theme-label">Theme token</text></svg>', '```',
].join('\n')
const thread = { thread_id: 'previews', mode: 'chat', title: 'Preview regression', workspace_id: 'personal', archived: false }
const previewBackend = () => createSmokeBackend({ handle: async (request, response) => {
  const url = new URL(request.url, 'http://localhost')
  const json = body => { response.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(body)); return true }
  if (url.pathname === '/api/v1/threads') return json({ items: url.searchParams.get('archived') === 'true' ? [] : [thread], next_offset: null })
  if (url.pathname.endsWith('/approval')) return json(null)
  if (url.pathname.endsWith('/messages')) return json({ items: [{ run_id: 'preview-run', message: 'Show previews', response: reply, attachments: [], activity: [] }], next_cursor: null })
  if (url.pathname.endsWith('/memory-receipts')) return json({ pending: false, items: [], suggestion_ids: [] })
  return false
} })

for (const { width, height } of [{ width: 1440, height: 980 }, { width: 900, height: 520 }]) {
  // Each launch uses a fresh profile; the fake backend has no user files or credentials.
  // 每次使用全新测试配置，伪后端不接触用户文件或凭据。
  const testBackend = await previewBackend()
  await runSmoke({ backend: testBackend, viewport: { width, height }, screenshot: path.join(output, `previews-${width}.png`), verify: async function () {
    const wait = async fn => { for (let n = 0; n < 120; n++) { if (fn()) return; await new Promise(resolve => setTimeout(resolve, 40)) } throw Error('Preview UI did not load') }
    const check = (condition, message) => { if (!condition) throw Error(message) }
    const edit = (field, value, event = 'change') => {
      field.value = value
      if (field.type === 'text' && event === 'change') field.dispatchEvent(new Event('input', { bubbles: true }))
      field.dispatchEvent(new Event(event, { bubbles: true }))
    }
    const selectMode = name => [...document.querySelectorAll('.appearance-controls .segmented button')].find(button => name.test(button.textContent.trim())).click()
    location.hash = '#settings'
    await wait(() => document.querySelector('.appearance-preview .reply-svg'))
    const preview = document.querySelector('.appearance-preview .reply-svg')
    document.querySelector('input[name="palette"][value="slate"]').click()
    await wait(() => document.documentElement.dataset.palette === 'slate')
    document.querySelector('input[name="palette"][value="custom"]').click()
    const field = role => document.querySelectorAll('.custom-palette-fields input[type=text]')[role]
    await wait(() => field(1))
    selectMode(/^(Light|浅色)$/)
    await wait(() => /浅色|Light/.test(document.querySelector('.custom-palette-fields legend')?.textContent))
    edit(field(0), '#F3E0CF')
    edit(field(1), '#804522')
    await wait(() => getComputedStyle(document.body).backgroundColor === 'rgb(243, 224, 207)')
    selectMode(/^(Dark|深色)$/)
    await wait(() => /深色|Dark/.test(document.querySelector('.custom-palette-fields legend')?.textContent))
    edit(field(0), '#1C3240')
    edit(field(1), '#A3B6C0')
    await wait(() => getComputedStyle(document.body).backgroundColor === 'rgb(28, 50, 64)')
    edit(field(0), 'invalid')
    await wait(() => field(0).getAttribute('aria-invalid') === 'true')
    check(getComputedStyle(document.body).backgroundColor === 'rgb(28, 50, 64)', 'Invalid color changed the applied palette')
    edit(field(0), '#1C3240')
    const font = document.querySelector('.font-trigger')
    const localFont = window.desktop?.platform === 'win32'
    const preferredFont = localFont ? '[data-font-family="Consolas"]' : '[data-font-preset="serif"]'
    font.click()
    await wait(() => document.querySelector(preferredFont))
    document.querySelector(preferredFont).click()
    edit(document.querySelector('#appearance-font-size'), '19', 'input')
    await wait(() => getComputedStyle(document.body).fontSize === '19px')
    if (localFont) check(getComputedStyle(document.body).fontFamily.includes('Consolas'), 'Selected local font was not applied')
    check(document.querySelector('.appearance-preview .reply-svg') === preview, 'A settings edit reloaded the live SVG')
    const saved = JSON.parse(localStorage.getItem('adaptive.preferences'))
    check(saved.customPalettes.light.background === '#F3E0CF' && saved.customPalettes.dark.accent === '#A3B6C0', 'Both palettes must be persisted')
    check(saved.fontSize === 19 && (localFont ? saved.font === 'custom' && saved.customFont === 'Consolas' : saved.font === 'serif'), 'Selected typography must be persisted')
    // Exercise the bundled face in the wide renderer and the local font in the narrow renderer.
    // 宽窗口验证应用附带的字体，窄窗口验证自定义本机字体。
    if (innerWidth > 1000) {
      font.click()
      await wait(() => document.querySelector('[data-font-preset="geist"]'))
      document.querySelector('[data-font-preset="geist"]').click()
    }
    selectMode(/^(System|跟随系统)$/)
    document.querySelector('.sidebar-session').click()
    await wait(() => document.querySelectorAll('.reply-demo').length === 2)
    return { previews: 2 }
  }, inspect: async ({ evaluate, command }) => {
    const flat = node => [node.frame, ...(node.childFrames ?? []).flatMap(flat)]
    const attached = new Map()
    let svg, html
    for (let attempt = 0; attempt < 60 && !(svg && html); attempt++) {
      const { targetInfos } = await command('Target.getTargets')
      for (const target of targetInfos.filter(t => t.type === 'iframe')) {
        if (!attached.has(target.targetId)) attached.set(target.targetId, (await command('Target.attachToTarget', { targetId: target.targetId, flatten: true })).sessionId)
        const sessionId = attached.get(target.targetId)
        const tree = await command('Page.getFrameTree', {}, sessionId)
        for (const frame of flat(tree.frameTree)) {
          const { executionContextId } = await command('Page.createIsolatedWorld', { frameId: frame.id, worldName: 'preview-regression' }, sessionId)
          const found = await command('Runtime.evaluate', { contextId: executionContextId,
            expression: '({svg:!!document.querySelector("svg#preview-svg"),html:!!document.querySelector("#preview-html")})', returnByValue: true }, sessionId)
          if (found.result.value?.svg) svg = { executionContextId, sessionId }
          if (found.result.value?.html) html = { executionContextId, sessionId }
        }
      }
      if (!(svg && html)) await new Promise(resolve => setTimeout(resolve, 50))
    }
    assert.ok(svg && html, 'Expected both opaque-origin inner documents: ' + JSON.stringify({ tree: await command('Page.getFrameTree'), targets: await command('Target.getTargets') }))
    const inside = async ({ executionContextId: contextId, sessionId }, expression) => {
      const result = await command('Runtime.evaluate', { contextId, expression, awaitPromise: true, returnByValue: true }, sessionId)
      assert.ok(!result.exceptionDetails, JSON.stringify(result.exceptionDetails))
      return result.result.value
    }
    const themes = []
    for (const mode of ['dark', 'light', 'dark']) {
      await command('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: mode }] })
      const deadline = Date.now() + 4000
      const ready = `getComputedStyle(document.documentElement).colorScheme === ${JSON.stringify(mode)}` +
        (width > 1000 ? ' && [...document.fonts].some(face => face.family.includes("Geist Variable") && face.status === "loaded")' : '')
      while (Date.now() < deadline && !await inside(svg, ready)) await new Promise(resolve => setTimeout(resolve, 40))
      const colors = await inside(svg, `(()=>{
        const ctx=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
        const rgba=c=>{ctx.clearRect(0,0,1,1);ctx.fillStyle='#ff00ff';ctx.fillStyle=c;ctx.fillRect(0,0,1,1);return [...ctx.getImageData(0,0,1,1).data]};
        const css=id=>getComputedStyle(document.getElementById(id));
        const root=getComputedStyle(document.documentElement);
        return {mode:root.colorScheme,background:rgba(root.getPropertyValue('--preview-bg')),artboard:rgba(css('background').fill),
          surface:rgba(root.getPropertyValue('--preview-surface')),text:rgba(root.getPropertyValue('--preview-text')),
          themeAccent:rgba(root.getPropertyValue('--preview-accent')),themedLabel:rgba(css('themed-label').fill),
          white:rgba(css('white').fill),modern:rgba(css('modern').fill),gradientA:rgba(css('stop-a').stopColor),gradientB:rgba(css('stop-b').stopColor),
          darkPanel:rgba(css('dark-panel').fill),schemePanel:rgba(css('scheme-panel').fill),nested:rgba(css('nested-label').fill),
          accent:rgba(css('accent').fill),label:rgba(css('label').fill),empty:css('empty').fill,mask:rgba(css('mask-fill').fill),
          font:css('nested-label').fontFamily,size:css('nested-label').fontSize,fixedSize:css('label').fontSize,
          fonts:[...document.fonts].map(face=>({family:face.family,status:face.status}))};
      })()`)
      assert.equal(colors.mode, mode, 'Existing SVG must update on an OS theme change')
      for (const key of ['white', 'modern', 'gradientA', 'gradientB', 'darkPanel', 'schemePanel']) {
        assert.deepEqual(colors[key], colors.surface, `${key} did not follow the ${mode} surface`)
      }
      assert.deepEqual(colors.artboard, colors.background, 'A neutral gradient backdrop must remain distinct from its cards')
      assert.deepEqual(colors.label, colors.text)
      assert.deepEqual(colors.nested, colors.text, 'tspan must be treated as text paint')
      assert.deepEqual(colors.themedLabel, colors.themeAccent, 'CSS variables must retain their authored roles')
      assert.equal(colors.size, '22px', 'SVG labels without their own size follow the app typography')
      assert.equal(colors.fixedSize, '15px', 'SVG labels with an explicit size retain their layout')
      const expectedFont = width > 1000 ? /Geist Variable/ : process.platform === 'win32' ? /Consolas/ : /serif$/
      assert.match(colors.font, expectedFont)
      if (width > 1000) {
        assert.ok(colors.fonts.some(face => face.family.includes('Geist Variable') && face.status === 'loaded'),
          'Bundled Geist must load inside the sandbox: ' + JSON.stringify(colors.fonts))
      }
      assert.deepEqual(colors.accent, [217, 64, 64, 255], 'Semantic colors must survive theme conversion')
      assert.equal(colors.empty, 'none')
      assert.deepEqual(colors.mask, [255, 255, 255, 255], 'Mask luminance must remain unchanged')
      themes.push({ mode, colors })
    }
    assert.notDeepEqual(themes[0].colors.background, themes[1].colors.background)
    assert.notDeepEqual(themes[0].colors.themeAccent, themes[1].colors.themeAccent)
    const heights = await evaluate(`(async()=>{const samples=[];for(let n=0;n<25;n++){samples.push(document.querySelector('.reply-html').getBoundingClientRect().height);await new Promise(r=>setTimeout(r,50))}return samples})()`)
    assert.ok(heights.every(height => height >= 240 && height <= 560), 'HTML viewport must stay within the preset range: ' + heights)
    assert.ok(Math.abs(heights[0] - Math.min(560, Math.max(240, height * .6))) < 1, 'Preview must follow the window height')
    assert.ok(Math.max(...heights) - Math.min(...heights) < 1, 'Animation changed the message height')
    const scrolling = await inside(html, `(()=>{document.getElementById('animated').style.animation='none';document.getElementById('animated').style.height='1800px';const root=document.scrollingElement;root.scrollTop=100000;const button=document.querySelector('button');button.click();return {height:root.clientHeight,scrollHeight:root.scrollHeight,scrollTop:root.scrollTop,interactive:button.textContent==='INTERACTION_OK'}})()`)
    assert.ok(scrolling.scrollHeight > scrolling.height && scrolling.scrollTop > 0, 'Tall content must remain scrollable inside the preview')
    assert.ok(scrolling.interactive, 'Sandbox interactions stopped working')
    const isolation = await evaluate(`(()=>{const frame=document.querySelector('.reply-html'),before=frame.getBoundingClientRect().height;window.postMessage({kind:'reply-preview-size',id:frame.dataset.previewId,height:99999},'*');return new Promise(resolve=>setTimeout(()=>resolve({before,after:frame.getBoundingClientRect().height,sandbox:frame.getAttribute('sandbox')}),80))})()`)
    assert.equal(isolation.before, isolation.after, 'A forged resize must be ignored')
    assert.equal(isolation.sandbox, 'allow-scripts')
    const diagnostic = { width, height, themes, heights, scrolling, isolation }
    await writeFile(path.join(output, `previews-${width}.json`), JSON.stringify(diagnostic, null, 2) + '\n')
    console.log('Reply preview checks:', JSON.stringify({ width, themes: themes.map(t => t.mode), height: heights[0], scrolling }))
    await evaluate("document.querySelector('.reply-svg').scrollIntoView({block:'end'})")
  } })
}
