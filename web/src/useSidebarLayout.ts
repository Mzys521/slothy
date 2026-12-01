import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { readLocal, writeLocal } from './preferences'

export const minimumSidebarWidth = 208
const maximumSidebarWidth = 400
const defaultSidebarWidth = 232
const storageKey = 'adaptive.sidebarLayout'

export function useSidebarLayout() {
  const saved = readLocal<{ width?: number; hidden?: boolean }>(storageKey, {})
  const savedWidth = saved.width
  const preferredWidth = ref(typeof savedWidth === 'number' && Number.isFinite(savedWidth)
    ? Math.max(minimumSidebarWidth, Math.min(maximumSidebarWidth, Math.round(savedWidth))) : defaultSidebarWidth)
  const hidden = ref(saved.hidden === true)
  const viewportWidth = ref(window.innerWidth)
  // Match the shell breakpoint. The narrow layout uses a transient drawer.
  // 与壳层 CSS 的断点一致；窄屏使用临时抽屉。
  const narrow = computed(() => viewportWidth.value <= 760)
  const drawerOpen = ref(false)
  const resizing = ref(false)
  const widthLimit = computed(() => Math.max(minimumSidebarWidth,
    Math.min(maximumSidebarWidth, Math.floor(viewportWidth.value * .42))))
  const sidebarWidth = computed(() => narrow.value
    ? Math.min(preferredWidth.value, Math.floor(viewportWidth.value * .85))
    : Math.min(preferredWidth.value, widthLimit.value))
  const visible = computed(() => narrow.value ? drawerOpen.value : !hidden.value)
  let drag: { handle: HTMLElement; pointerId: number; startX: number; width: number } | undefined

  function save() {
    writeLocal(storageKey, { width: preferredWidth.value, hidden: hidden.value })
  }

  function setWidth(width: number) {
    preferredWidth.value = Math.min(widthLimit.value, Math.max(minimumSidebarWidth, Math.round(width)))
  }

  function startResize(event: PointerEvent) {
    if (event.button !== 0 || drag || narrow.value || !visible.value) return
    const handle = event.currentTarget as HTMLElement
    event.preventDefault()
    handle.setPointerCapture(event.pointerId)
    drag = { handle, pointerId: event.pointerId, startX: event.clientX, width: sidebarWidth.value }
    resizing.value = true
    // Track the pointer across the workspace even if the moving handle loses capture.
    // 即使移动中的分隔条失去指针捕获，也能继续在工作区内拖动。
    window.addEventListener('pointermove', resize, true)
    window.addEventListener('pointerup', finishResize, true)
    window.addEventListener('pointercancel', finishResize, true)
    window.addEventListener('blur', stopResize)
  }

  function resize(event: PointerEvent) {
    if (drag?.pointerId !== event.pointerId) return
    if (event.buttons & 1) setWidth(drag.width + event.clientX - drag.startX)
    else stopResize()
  }

  function finishResize(event: PointerEvent) {
    if (drag?.pointerId === event.pointerId) stopResize()
  }

  function stopResize() {
    if (!drag) return
    const { handle, pointerId } = drag
    drag = undefined
    resizing.value = false
    window.removeEventListener('pointermove', resize, true)
    window.removeEventListener('pointerup', finishResize, true)
    window.removeEventListener('pointercancel', finishResize, true)
    window.removeEventListener('blur', stopResize)
    if (handle.hasPointerCapture(pointerId)) handle.releasePointerCapture(pointerId)
    save()
  }

  function resizeByKey(event: KeyboardEvent) {
    const step = event.shiftKey ? 40 : 16
    switch (event.key) {
      case 'ArrowLeft': setWidth(sidebarWidth.value - step); break
      case 'ArrowRight': setWidth(sidebarWidth.value + step); break
      case 'Home': setWidth(minimumSidebarWidth); break
      case 'End': setWidth(widthLimit.value); break
      default: return
    }
    event.preventDefault()
    save()
  }

  function closeDrawer() { drawerOpen.value = false }

  function toggleSidebar() {
    stopResize()
    if (narrow.value) {
      drawerOpen.value = !drawerOpen.value
    } else {
      hidden.value = !hidden.value
      save()
    }
  }

  function updateViewport() {
    const wasNarrow = narrow.value
    viewportWidth.value = window.innerWidth
    if (wasNarrow !== narrow.value) {
      closeDrawer()
      stopResize()
    }
  }

  onMounted(() => window.addEventListener('resize', updateViewport))
  onBeforeUnmount(() => {
    window.removeEventListener('resize', updateViewport)
    stopResize()
  })

  return { sidebarWidth, widthLimit, narrow, visible, drawerOpen, resizing,
    closeDrawer, toggleSidebar, startResize, resizeByKey }
}
