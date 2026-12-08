/**
 * Main process entry point: owns window creation, the backend child lifecycle, IPC and request hardening.
 *
 * 主进程入口：负责窗口创建、后端子进程生命周期、IPC 与请求加固。
 */

const { app, BrowserWindow, WebContentsView, clipboard, dialog, ipcMain, nativeTheme, net, screen, session, shell } = require('electron')
const path = require('node:path')
const fs = require('node:fs/promises')
const { execFile } = require('node:child_process')
const { promisify } = require('node:util')
const { fileURLToPath, pathToFileURL } = require('node:url')
const { startBackend, stopBackend } = require('./backend.cjs')
const { selectWorkingDirectory } = require('./directory.cjs')
const { openArtifact } = require('./open-artifact.cjs')
const { confirmed, purgeManagedData } = require('./purge.cjs')
const desktop = require('../desktop.config.cjs')
const { displayVersion } = require('../package.json')

const distDirectory = path.join(__dirname, '..', 'dist')
const indexFile = path.join(distDirectory, 'index.html')
const splashFile = path.join(__dirname, 'assets', 'splash.html')
const devServer = !app.isPackaged ? process.env.VITE_DEV_SERVER_URL : undefined
let api = new URL(!app.isPackaged && process.env.DESKTOP_API_ORIGIN || desktop.apiOrigin)
if (!['http:', 'https:'].includes(api.protocol) || api.pathname !== '/' || api.username || api.password) {
  throw new Error('DESKTOP_API_ORIGIN must be an HTTP(S) origin without a path or credentials.')
}
if (devServer) {
  const url = new URL(devServer)
  if (url.protocol !== 'http:' || !['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)) {
    throw new Error('The Vite development server must use a loopback HTTP address.')
  }
}

let mainWindow
let backend
let quitting = false

if (app.isPackaged) {
  app.commandLine.removeSwitch('remote-debugging-port')
  app.commandLine.removeSwitch('remote-debugging-pipe')
  app.commandLine.removeSwitch('inspect')
  app.commandLine.removeSwitch('inspect-brk')
}

/**
 * Reports whether a URL is the trusted application page (dev server origin or the packaged index file).
 *
 * 判断某个 URL 是否为可信应用页面（开发服务器源或打包后的 index 文件）。
 *
 * @param url - Candidate URL string. / 待判断的 URL 字符串。
 * @returns `true` for the real app page, `false` for anything else. / 真正的应用页面返回 `true`，其余返回 `false`。
 */
function isAppPage(url) {
  try {
    const target = new URL(url)
    if (devServer) return target.origin === new URL(devServer).origin
    return target.protocol === 'file:' && path.resolve(fileURLToPath(target)) === path.resolve(indexFile)
  } catch {
    return false
  }
}

/**
 * Reports whether a frame is the top-level app frame, never a nested or remote frame.
 *
 * 判断某个 frame 是否为顶层应用 frame，而非嵌套或远程 frame。
 *
 * @param frame - Electron `WebFrameMain` (may be null). / Electron `WebFrameMain`（可能为 null）。
 * @returns `true` only for the trusted top frame. / 只有可信顶层 frame 才返回 `true`。
 */
function isAppFrame(frame) {
  return Boolean(frame && !frame.parent && isAppPage(frame.url))
}

/** Read only established system font family names in the desktop user session. / 仅读取当前系统已安装的字体家族名称。 */
async function listSystemFonts() {
  if (process.platform !== 'win32') return []
  const powershell = path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
  const script = [
    "$ErrorActionPreference = 'Stop'",
    "$ProgressPreference = 'SilentlyContinue'",
    '[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)',
    'Add-Type -AssemblyName System.Drawing',
    '$fonts = [System.Drawing.Text.InstalledFontCollection]::new()',
    'try {',
    '  $names = @($fonts.Families | ForEach-Object { $_.Name } | Sort-Object -Unique)',
    '  ConvertTo-Json -InputObject $names -Compress',
    '} finally { $fonts.Dispose() }',
  ].join('\n')
  const { stdout } = await promisify(execFile)(powershell, ['-NoLogo', '-NoProfile', '-NonInteractive', '-Command', script], {
    encoding: 'utf8', windowsHide: true, timeout: 10_000, maxBuffer: 512 * 1024,
  })
  const names = JSON.parse(stdout.trim())
  if (!Array.isArray(names) || names.some(name => typeof name !== 'string')) throw new Error('Invalid system font list.')
  return names
}

/**
 * Opens an http(s) link in the operating system browser; other protocols are ignored.
 *
 * 在操作系统浏览器中打开 http(s) 链接；其他协议一律忽略。
 *
 * @param url - Target link requested by the page. / 页面请求的目标链接。
 */
function openExternal(url) {
  try {
    const target = new URL(url)
    if (['https:', 'http:'].includes(target.protocol)) {
      void shell.openExternal(target.href).catch(error => console.error('Could not open link:', error.message))
    }
  } catch {
    // Unsupported navigation requests stay inside the sandbox.
    // 不支持的导航请求会被限制在沙箱内。
  }
}

/**
 * Installs the origin/token rewrite rules and the custom `file` protocol used by packaged builds.
 *
 * 安装打包构建所需的源/令牌改写规则与自定义 `file` 协议。
 */
function configureProductionRequests() {
  const desktopSession = session.defaultSession
  const filter = { urls: [api.origin + '/api/v1/*'] }

  desktopSession.webRequest.onBeforeSendHeaders(filter, (details, callback) => {
    if (details.frame?.parent) return callback({ cancel: true })
    if (!isAppFrame(details.frame)) return callback({ cancel: true })
    const headers = { ...details.requestHeaders }
    for (const name of Object.keys(headers)) {
      if (name.toLowerCase() === 'origin') delete headers[name]
    }
    // Match an origin already accepted by the existing local FastAPI server.
    // 匹配本地 FastAPI 服务器已接受过的来源。
    headers.Origin = desktop.apiRequestOrigin
    if (backend) headers['X-Slothy-Token'] = backend.token
    callback({ requestHeaders: headers })
  })

  desktopSession.webRequest.onHeadersReceived(filter, (details, callback) => {
    if (!isAppFrame(details.frame)) return callback({})
    const headers = { ...details.responseHeaders }
    for (const name of Object.keys(headers)) {
      if (name.toLowerCase() === 'access-control-allow-origin') delete headers[name]
    }
    headers['Access-Control-Allow-Origin'] = [devServer ? new URL(devServer).origin : 'null']
    callback({ responseHeaders: headers })
  })

  desktopSession.protocol.handle('file', async request => {
    const url = new URL(request.url)
    if (url.hostname) return new Response('Not found', { status: 404 })
    // Avatar image URLs do not pass through window.fetch.
    // 头像图片 URL 不经过 window.fetch。
    const apiPath = url.pathname.replace(/^\/[a-zA-Z]:(?=\/api\/v1\/)/, '')
    if (apiPath === '/api/v1/account/avatar') {
      try {
        return await fetch(new URL(apiPath + url.search, api.origin).href, {
          headers: backend ? { 'X-Slothy-Token': backend.token } : {},
        })
      } catch {
        return new Response('The backend is unavailable.', { status: 502 })
      }
    }
    const file = fileURLToPath(url)
    const relative = path.relative(distDirectory, file)
    if (relative.startsWith('..') || path.isAbsolute(relative)) {
      return new Response('Not found', { status: 404 })
    }
    return net.fetch(request, { bypassCustomProtocolHandlers: true })
  })
}

function toggleMaximize(window) {
  if (window?.isMaximized()) window.unmaximize()
  else window?.maximize()
  return window?.isMaximized() ?? false
}

/** Covers the main window with the local startup page and returns its exit transition. */
async function showSplash(window) {
  const container = window.contentView
  const view = new WebContentsView({
    webPreferences: {
      // Use a separate session so the desktop's file handler never intercepts splash assets.
      partition: 'slothy-splash',
      preload: path.join(__dirname, 'splash-preload.cjs'),
      sandbox: true,
      devTools: !app.isPackaged,
    },
  })
  const contents = view.webContents
  const splashUrl = pathToFileURL(splashFile).href
  const isSplashFrame = frame => Boolean(frame && !frame.parent && frame.url === splashUrl)
  const finished = Promise.withResolvers()
  let disposed = false
  const resize = () => {
    const { width, height } = container.getBounds()
    view.setBounds({ x: 0, y: 0, width, height })
  }
  const focus = () => contents.focus()
  const syncMaximized = () => contents.send('startup:maximized', window.isMaximized())
  const dispose = () => {
    if (disposed) return
    disposed = true
    finished.resolve()
    container.removeListener('bounds-changed', resize)
    window.removeListener('focus', focus)
    window.removeListener('maximize', syncMaximized)
    window.removeListener('unmaximize', syncMaximized)
    window.removeListener('closed', dispose)
    if (!window.isDestroyed()) container.removeChildView(view)
    if (!contents.isDestroyed()) contents.close()
  }
  contents.ipc.on('startup:window', (event, action) => {
    if (!isSplashFrame(event.senderFrame) || quitting) return
    if (action === 'minimize') window.minimize()
    if (action === 'maximize') toggleMaximize(window)
    if (action === 'close') window.close()
  })
  contents.ipc.on('startup:finished', event => {
    if (isSplashFrame(event.senderFrame)) finished.resolve()
  })
  contents.setWindowOpenHandler(() => ({ action: 'deny' }))
  contents.on('will-navigate', event => event.preventDefault())
  contents.once('render-process-gone', dispose)
  view.setBackgroundColor('#00000000')
  container.addChildView(view)
  resize()
  container.on('bounds-changed', resize)
  window.on('focus', focus)
  window.on('maximize', syncMaximized)
  window.on('unmaximize', syncMaximized)
  window.once('closed', dispose)
  await contents.loadFile(splashFile)
  if (quitting || window.isDestroyed()) return
  window.show()
  if (window.isFocused()) focus()

  return async () => {
    if (disposed) return
    const timeout = setTimeout(finished.resolve, 1000)
    contents.send('startup:reveal')
    await finished.promise
    clearTimeout(timeout)
    dispose()
  }
}

/** Creates the native window used for both startup and the workspace. */
function createWindow() {
  const area = screen.getPrimaryDisplay().workAreaSize
  const window = new BrowserWindow({
    ...desktop.window,
    width: Math.min(desktop.window.width, area.width),
    height: Math.min(desktop.window.height, area.height),
    title: desktop.productName,
    icon: path.join(app.getAppPath(), desktop.icon),
    show: false,
    frame: false,
    titleBarStyle: 'hidden',
    roundedCorners: true,
    autoHideMenuBar: true,
    backgroundColor: nativeTheme.shouldUseDarkColors ? '#202b25' : '#dce7dc',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      webviewTag: false,
      devTools: !app.isPackaged,
      focusOnNavigation: false,
    },
  })
  mainWindow = window
  const contents = window.webContents
  window.on('closed', () => { mainWindow = undefined })
  window.on('page-title-updated', event => event.preventDefault())
  window.on('maximize', () => contents.send('desktop:maximized', true))
  window.on('unmaximize', () => contents.send('desktop:maximized', false))
  contents.setWindowOpenHandler(details => {
    if (isAppPage(details.referrer.url)) openExternal(details.url)
    return { action: 'deny' }
  })
  contents.on('will-navigate', (event, url) => {
    if (isAppPage(url)) return
    event.preventDefault()
    openExternal(url)
  })
  contents.on('will-attach-webview', event => event.preventDefault())
  contents.on('did-fail-load', (_event, code, message, url, isMainFrame) => {
    if (isMainFrame && code !== -3) console.error('Page load failed:', code, message, url)
  })
  return window
}

/** Waits for Vue to render the workspace, onboarding or retry screen. */
async function loadWorkspace(window) {
  const contents = window.webContents
  const ready = Promise.withResolvers()
  const startupIpc = contents.ipc
  const onReady = event => { if (isAppFrame(event.senderFrame)) ready.resolve() }
  const onRendererGone = (_event, details) => ready.reject(new Error('Slothy 界面进程已退出 (' + details.reason + ')。'))
  const onClosed = () => ready.resolve()
  startupIpc.on('desktop:renderer-ready', onReady)
  contents.once('render-process-gone', onRendererGone)
  window.once('closed', onClosed)
  const deadline = Promise.withResolvers()
  const timeout = setTimeout(() => deadline.reject(new Error('Slothy 界面初始化超时，请重新打开应用。')), 45_000)
  try {
    const load = devServer ? window.loadURL(devServer) : window.loadFile(indexFile)
    await Promise.race([deadline.promise, Promise.all([load, ready.promise])])
  } finally {
    clearTimeout(timeout)
    startupIpc.removeListener('desktop:renderer-ready', onReady)
    contents.removeListener('render-process-gone', onRendererGone)
    window.removeListener('closed', onClosed)
  }
}

/**
 * Asks the user how to treat existing business data and applies the chosen recovery action.
 *
 * 询问用户如何处理已有业务数据，并执行所选恢复操作；任何情况下都不隐式删除数据。
 *
 * @param backendHandle - Handle returned by `startBackend` carrying `recovery`. / 携带恢复状态的后端句柄。
 * @returns `true` to restart the backend with the decision applied, `false` to quit. / `true` 表示重启后端应用该决定，`false` 表示退出。
 */
async function resolveStorageRecovery(window, backendHandle) {
  const state = backendHandle.recovery ?? {}
  const databases = (state.databases ?? [])
    .map(item => `${item.name}: ${item.status}${item.detail ? ' (' + item.detail + ')' : ''}`)
    .join('\n')
  const keepable = state.status === 'legacy' || state.status === 'empty'
  const buttons = keepable
    ? ['继续使用原目录', '备份后重新开始', '退出']
    : ['备份后重新开始', '退出']
  const { response } = await dialog.showMessageBox(window, {
    type: 'warning',
    title: desktop.productName,
    message: '已有业务数据需要确认',
    detail: (state.detail || '业务数据结构无法直接使用。') +
      '\n不会自动删除任何数据。' +
      (keepable ? '\n「继续使用原目录」会先备份，再用当前迁移升级原数据。' : '') +
      '\n「备份后重新开始」会先备份并校验，然后创建新库。' +
      (databases ? '\n\n' + databases : ''),
    buttons,
    defaultId: 0,
    cancelId: buttons.length - 1,
    noLink: true,
  })
  if (response >= buttons.length - 1) return false
  const action = keepable && response === 0 ? 'adopt' : 'reset'
  const result = await fetch(`${backendHandle.origin}/api/v1/storage/recovery/${action}`, {
    method: 'POST', headers: { 'X-Slothy-Token': backendHandle.token },
    signal: AbortSignal.timeout(120_000),
  })
  if (!result.ok) {
    const body = await result.json().catch(() => ({}))
    throw new Error(body.message || `存储恢复失败 (${result.status})。`)
  }
  const applied = await result.json().catch(() => ({}))
  if (action === 'reset') {
    dialog.showMessageBox({
      type: 'info', title: desktop.productName, message: '已备份原数据并重新开始',
      detail: applied.backup ? `备份目录：${applied.backup}` : '已完成。', buttons: ['继续'], noLink: true,
    }).catch(() => {})
  }
  return true
}

app.setName(desktop.productName)
app.setAppUserModelId(desktop.appId)
if (!app.isPackaged && process.env.DESKTOP_USER_DATA) app.setPath('userData', process.env.DESKTOP_USER_DATA)
const ownsInstance = app.requestSingleInstanceLock()
if (!ownsInstance) app.quit()
app.on('second-instance', () => {
  const window = mainWindow
  if (!window || quitting) return
  if (window.isMinimized()) window.restore()
  if (window.isVisible()) window.focus()
})

app.whenReady().then(async () => {
  if (!ownsInstance) return
  const window = createWindow()
  const cancelStartup = () => { if (!quitting) app.quit() }
  window.once('closed', cancelStartup)
  const dismissSplash = await showSplash(window)
  if (quitting || window.isDestroyed()) return
  if (app.isPackaged || !process.env.DESKTOP_API_ORIGIN) {
    const start = () => startBackend({
      resourcesPath: process.resourcesPath,
      userData: app.getPath('userData'),
      development: !app.isPackaged,
      onSpawn: child => { backend = { child } },
    })
    backend = await start()
    if (quitting) return
    if (backend.recovery) {
      const recovered = await resolveStorageRecovery(window, backend)
      if (quitting) return
      if (!recovered) { app.quit(); return }
      // The decision only takes effect when the service reopens its stores.
      // 恢复决定需要服务重新打开存储后才生效。
      await stopBackend(backend)
      if (quitting) return
      backend = await start()
      if (quitting) return
    }
    api = new URL(backend.origin)
    backend.child.once('exit', code => {
      if (!quitting) {
        dialog.showErrorBox('slothy', '本地服务意外退出 (' + code + ')。请重新打开 slothy。\n' + backend.getLastError())
        app.quit()
      }
    })
  }
  session.defaultSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false))
  session.defaultSession.setPermissionCheckHandler(() => false)
  configureProductionRequests()
  ipcMain.handle('desktop:get-app-info', event => {
    if (!isAppFrame(event.senderFrame)) throw new Error('Untrusted IPC sender.')
    return { name: desktop.productName, version: displayVersion || app.getVersion(), platform: process.platform }
  })
  /**
   * Resolves the sender window after validating that the IPC frame is trusted.
   *
   * 在确认 IPC 来源 frame 可信后解析发送方窗口。
   *
   * @param event - Electron IPC event. / Electron IPC 事件。
   * @returns Owning window, or `null` when unavailable. / 所属窗口；不可用时返回 `null`。
   */
  const fromWindow = event => {
    if (!isAppFrame(event.senderFrame)) throw new Error('Untrusted IPC sender.')
    return BrowserWindow.fromWebContents(event.sender)
  }
  ipcMain.handle('desktop:get-api-origin', event => {
    fromWindow(event)
    return api.origin
  })
  // Window-control and trusted-desktop IPC handlers; every one validates the sender frame.
  // 窗口控制与可信桌面 IPC 处理器；每个处理器都会校验发送方 frame。
  ipcMain.handle('desktop:minimize', event => { fromWindow(event)?.minimize() })
  ipcMain.handle('desktop:toggle-maximize', event => toggleMaximize(fromWindow(event)))
  ipcMain.handle('desktop:is-maximized', event => fromWindow(event)?.isMaximized() ?? false)
  ipcMain.handle('desktop:close', event => { fromWindow(event)?.close() })
  // Directory selection stays in the main process so the renderer only receives a path.
  // 目录选择保留在主进程，渲染进程只会收到路径。
  ipcMain.handle('desktop:select-directory', async event => {
    return selectWorkingDirectory(dialog, fromWindow(event))
  })
  ipcMain.handle('desktop:list-system-fonts', event => {
    fromWindow(event)
    return listSystemFonts()
  })
  ipcMain.handle('desktop:open-artifact', (event, threadId, artifactId) => {
    fromWindow(event)
    return openArtifact(shell, api.origin, backend?.token, threadId, artifactId)
  })
  // Clipboard writes are validated and bounded before reaching the native clipboard.
  // 剪贴板写入在进入原生剪贴板前先做类型与长度校验。
  ipcMain.handle('desktop:write-clipboard', (event, text) => {
    fromWindow(event)
    if (typeof text !== 'string' || text.length > 2_000_000) throw new Error('Invalid clipboard text.')
    clipboard.writeText(text)
  })

  /**
   * Stops the backend, purges application-managed data and clears browser storage.
   *
   * 停止后端、清除应用管理的数据并清理浏览器存储；返回失败与残留清单。
   */
  ipcMain.handle('desktop:purge-local-data', async (event, confirmation) => {
    if (!isAppFrame(event.senderFrame)) throw new Error('Untrusted IPC sender.')
    if (!confirmed(confirmation)) throw new Error('Explicit confirmation phrase is required.')
    if (backend) {
      await stopBackend(backend)
      backend = undefined
    }
    const result = await purgeManagedData(app.getPath('userData'))
    try {
      await session.defaultSession.clearStorageData()
      await session.defaultSession.clearCache()
      await session.defaultSession.clearCodeCaches?.({})
    } catch (error) {
      result.failed.push({
        path: 'browser storage',
        error: error instanceof Error ? error.message : String(error),
      })
    }
    return { ok: result.failed.length === 0 && result.remaining.length === 0, ...result }
  })

  /** Opens the application-managed log directory in the OS file manager. / 打开应用日志目录。 */
  ipcMain.handle('desktop:open-logs', async event => {
    fromWindow(event)
    const logs = path.join(app.getPath('userData'), 'data', 'logs')
    await fs.mkdir(logs, { recursive: true })
    const error = await shell.openPath(logs)
    if (error) throw new Error(error)
  })

  /** Relaunches the desktop process after a completed purge. / 清除完成后重新启动桌面进程。 */
  ipcMain.handle('desktop:restart-app', event => {
    if (!isAppFrame(event.senderFrame)) throw new Error('Untrusted IPC sender.')
    app.relaunch()
    app.quit()
  })
  window.setBackgroundColor(desktop.window.backgroundColor)
  await loadWorkspace(window)
  if (quitting || window.isDestroyed()) return
  await dismissSplash()
  if (quitting || window.isDestroyed()) return
  window.removeListener('closed', cancelStartup)
  if (window.isFocused()) window.webContents.focus()
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      const window = createWindow()
      window.setBackgroundColor(desktop.window.backgroundColor)
      void loadWorkspace(window).then(() => {
        if (!quitting && !window.isDestroyed()) {
          window.show()
          window.webContents.focus()
        }
      }).catch(error => {
        if (!window.isDestroyed()) window.destroy()
        dialog.showErrorBox('slothy', error.message)
      })
    }
  })
}).catch(error => {
  if (quitting) return
  console.error(error)
  dialog.showErrorBox('slothy 启动失败', error.message)
  app.quit()
})

app.on('before-quit', event => {
  if (quitting) return
  quitting = true
  if (backend) {
    event.preventDefault()
    void stopBackend(backend).finally(() => app.quit())
  }
})

app.on('window-all-closed', () => {
  if (!quitting && process.platform !== 'darwin') app.quit()
})
