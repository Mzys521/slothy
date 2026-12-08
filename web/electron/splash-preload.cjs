const { ipcRenderer } = require('electron')

window.addEventListener('DOMContentLoaded', () => {
  const surface = document.querySelector('.startup')
  const maximize = document.querySelector('[data-window-action="maximize"]')
  const chinese = navigator.language.startsWith('zh')

  function setMaximized(value) {
    maximize.classList.toggle('is-maximized', value)
    const label = value ? (chinese ? '还原窗口' : 'Restore window') : (chinese ? '最大化' : 'Maximize')
    maximize.setAttribute('aria-label', label)
    maximize.title = label
  }

  if (chinese) {
    document.documentElement.lang = 'zh-CN'
    document.querySelector('[role="progressbar"]').setAttribute('aria-label', '正在启动 Slothy')
    for (const button of document.querySelectorAll('[data-label-zh]')) {
      button.setAttribute('aria-label', button.dataset.labelZh)
      button.title = button.dataset.labelZh
    }
  }
  for (const button of document.querySelectorAll('[data-window-action]')) {
    button.addEventListener('click', () => ipcRenderer.send('startup:window', button.dataset.windowAction))
  }
  ipcRenderer.on('startup:maximized', (_event, value) => setMaximized(value))
  ipcRenderer.once('startup:reveal', () => {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
      ipcRenderer.send('startup:finished')
      return
    }
    const finish = event => {
      if (event.target !== surface || event.propertyName !== 'opacity') return
      surface.removeEventListener('transitionend', finish)
      ipcRenderer.send('startup:finished')
    }
    surface.addEventListener('transitionend', finish)
    surface.classList.add('leaving')
  })
}, { once: true })
