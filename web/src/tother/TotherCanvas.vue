<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, shallowRef, watch } from 'vue'
import { select } from 'd3-selection'
import { zoom, zoomIdentity } from 'd3-zoom'
import { t } from '../preferences'
import { boundsOf, canvasToolsSpace, goalNode, nodeHeight, nodeWidth, offsetPositions, reportNode, taskNode,
  type GraphEdge, type GraphNode, type Insets, type NodeLabel, type NodeOffset, type Point, type RunGraph } from './workbench'

const props = withDefaults(defineProps<{
  graph: RunGraph
  labels: Record<string, NodeLabel>
  selected: string
  selectedEdge: string
  editable: boolean
  insets?: Insets
}>(), { insets: () => ({ top: 120, right: 24, bottom: 150, left: 24 }) })
const emit = defineEmits<{
  select: [id: string, trigger: EventTarget | null]
  selectEdge: [edge: GraphEdge]
  connect: [from: string, to: string]
}>()
const viewport = ref<HTMLDivElement>()
const transform = shallowRef(zoomIdentity)
const offsets = reactive(new Map<string, NodeOffset>())
const positions = computed(() => offsetPositions(props.graph.nodes, offsets))
const nodes = computed(() => [...positions.value.values()])
const bounds = computed(() => boundsOf(nodes.value))
const sheet = computed(() => {
  const { minX, minY, maxX, maxY } = bounds.value
  const x = Math.min(0, minX - 32)
  const y = Math.min(0, minY - 32)
  return { x, y, width: maxX + 32 - x, height: maxY + 32 - y }
})
const sheetTransform = computed(() => {
  const { x, y, k } = transform.value
  const origin = sheet.value
  return 'translate(' + (x + origin.x * k) + 'px, ' + (y + origin.y * k) + 'px) scale(' + k + ')'
})
const link = ref<{ pointer: number; from: string; x: number; y: number }>()
const drag = ref<{ pointer: number; nodeId: string; start: Point; offset: NodeOffset; moved: boolean }>()
const marquee = ref<{ pointer: number; start: Point; end: Point }>()
const boxed = shallowRef(new Set<string>())
let suppressClick: string | undefined
const selectionBox = computed(() => {
  if (!marquee.value) return
  const { start, end } = marquee.value
  return {
    x: Math.min(start.x, end.x), y: Math.min(start.y, end.y),
    width: Math.abs(start.x - end.x), height: Math.abs(start.y - end.y),
  }
})
const byId = positions
const related = computed(() => new Set(props.graph.edges
  .filter(edge => edge.from === props.selected || edge.to === props.selected)
  .flatMap(edge => [edge.from, edge.to])))
let autoFit = true
const minZoom = 0.12
const behavior = zoom<HTMLDivElement, unknown>()
  .scaleExtent([minZoom, 2])
  .filter(event => event.type === 'wheel'
    ? !link.value && !drag.value && !marquee.value
    : !event.button && !link.value && !drag.value && !marquee.value
      && !(event.target instanceof Element && event.target.closest('[data-node-id], button, [data-link-control]')))
  .on('zoom', event => {
    if (event.sourceEvent) autoFit = false
    transform.value = event.transform
  })

let observer: ResizeObserver | undefined

function fit() {
  const box = viewport.value
  if (!box?.clientWidth || !box.clientHeight) return
  const { top, right, bottom, left } = props.insets
  const { minX, minY, maxX, maxY } = bounds.value
  const graphWidth = Math.max(1, maxX - minX)
  const graphHeight = Math.max(1, maxY - minY)
  const width = Math.max(1, box.clientWidth - left - right)
  const height = Math.max(1, box.clientHeight - top - bottom - canvasToolsSpace)
  const scale = Math.max(minZoom, Math.min(1, width / graphWidth, height / graphHeight))
  const x = left + (width - graphWidth * scale) / 2 - minX * scale
  const y = top + (height - graphHeight * scale) / 2 - minY * scale
  select(box).call(behavior.transform, zoomIdentity.translate(x, y).scale(scale))
  autoFit = true
}

function relayout() {
  offsets.clear()
  fit()
}

function scaleBy(factor: number) {
  autoFit = false
  if (viewport.value) select(viewport.value).call(behavior.scaleBy, factor)
}

function curve(x1: number, y1: number, x2: number, y2: number, horizontal = true) {
  const dx = x2 - x1
  const dy = y2 - y1
  const span = Math.abs(horizontal ? dx : dy)
  const cross = Math.abs(horizontal ? dy : dx)
  // Keep the bend shallow and the control points in order along the connecting axis.
  const bend = Math.min(0.16, span / (6 * Math.max(1, cross)), 36 / Math.max(1, Math.hypot(dx, dy)))
  const controlX = dx / 3 - dy * bend
  const controlY = dy / 3 + dx * bend
  return `M ${x1} ${y1} C ${x1 + controlX} ${y1 + controlY}, ${x2 - controlX} ${y2 - controlY}, ${x2} ${y2}`
}

const paths = computed(() => props.graph.edges.map(edge => {
  const from = byId.value.get(edge.from)!
  const to = byId.value.get(edge.to)!
  const dx = to.x - from.x
  const dy = to.y - from.y
  const horizontal = Math.abs(dx) > nodeWidth || Math.abs(dy) < nodeHeight
  const direction = Math.sign((horizontal ? dx : dy) || 1)
  const halfWidth = nodeWidth / 2
  const halfHeight = nodeHeight / 2
  const offsetX = horizontal ? direction * halfWidth : 0
  const offsetY = horizontal ? 0 : direction * halfHeight
  return {
    edge,
    path: curve(
      from.x + halfWidth + offsetX, from.y + halfHeight + offsetY,
      to.x + halfWidth - offsetX, to.y + halfHeight - offsetY,
      horizontal,
    ),
  }
}))

const linkPath = computed(() => {
  if (!link.value) return ''
  const source = byId.value.get(taskNode(link.value.from))
  if (!source) return ''
  return curve(source.x + nodeWidth, source.y + nodeHeight / 2, link.value.x, link.value.y)
})

function point(event: PointerEvent) {
  const bounds = viewport.value!.getBoundingClientRect()
  const [x, y] = transform.value.invert([event.clientX - bounds.left, event.clientY - bounds.top])
  return { x, y }
}

function startDrag(event: PointerEvent, node: GraphNode) {
  if (event.button !== 0) return
  suppressClick = undefined
  if (drag.value || link.value || marquee.value) return
  const button = event.currentTarget as HTMLButtonElement
  button.setPointerCapture(event.pointerId)
  drag.value = {
    pointer: event.pointerId,
    nodeId: node.id,
    start: { x: event.clientX, y: event.clientY },
    offset: offsets.get(node.id) ?? { dx: 0, dy: 0 },
    moved: false,
  }
}

function moveDrag(event: PointerEvent) {
  const motion = drag.value
  if (motion?.pointer !== event.pointerId) return
  const dx = event.clientX - motion.start.x
  const dy = event.clientY - motion.start.y
  if (!motion.moved && Math.hypot(dx, dy) <= 3) return
  motion.moved = true
  autoFit = false
  const { k } = transform.value
  offsets.set(motion.nodeId, { dx: motion.offset.dx + dx / k, dy: motion.offset.dy + dy / k })
}

function finishDrag(event: PointerEvent) {
  const motion = drag.value
  if (motion?.pointer !== event.pointerId) return
  if (motion.moved) suppressClick = motion.nodeId
  drag.value = undefined
}

function selectNode(event: MouseEvent, id: string) {
  if (event.detail !== 0 && suppressClick === id) {
    suppressClick = undefined
    return
  }
  suppressClick = undefined
  boxed.value = new Set()
  emit('select', id, event.currentTarget)
}

function startMarquee(event: PointerEvent) {
  if (!event.shiftKey || event.button !== 0 || !viewport.value || link.value || drag.value
    || (event.target instanceof Element && event.target.closest('[data-node-id], [data-link-control]'))) return
  event.preventDefault()
  const start = point(event)
  marquee.value = { pointer: event.pointerId, start, end: start }
  viewport.value.setPointerCapture(event.pointerId)
}

function cancelMarquee() {
  const pointer = marquee.value?.pointer
  marquee.value = undefined
  if (pointer !== undefined && viewport.value?.hasPointerCapture(pointer)) viewport.value.releasePointerCapture(pointer)
}

function finishMarquee() {
  const box = selectionBox.value
  if (!box) return
  boxed.value = new Set(nodes.value.filter(node => node.taskKey
    && node.x < box.x + box.width && node.x + nodeWidth > box.x
    && node.y < box.y + box.height && node.y + nodeHeight > box.y).map(node => node.id))
  cancelMarquee()
}

function startLink(event: PointerEvent, from: string) {
  if (event.button !== 0 || !props.editable || !viewport.value) return
  event.preventDefault()
  const { x, y } = point(event)
  link.value = { pointer: event.pointerId, from, x, y }
  viewport.value.setPointerCapture(event.pointerId)
}

function moveCanvasGesture(event: PointerEvent) {
  if (link.value?.pointer === event.pointerId) Object.assign(link.value, point(event))
  if (marquee.value?.pointer === event.pointerId) marquee.value.end = point(event)
}

function endCanvasGesture(event: PointerEvent) {
  if (marquee.value?.pointer === event.pointerId) {
    marquee.value.end = point(event)
    finishMarquee()
    return
  }
  const pending = link.value
  if (!pending || pending.pointer !== event.pointerId) return
  const target = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLElement>('[data-input-key]')
  if (props.editable && target && viewport.value?.contains(target) && target.dataset.inputKey) {
    emit('connect', pending.from, target.dataset.inputKey)
  }
  cancelLink()
}

function cancelLink() {
  const pointer = link.value?.pointer
  link.value = undefined
  if (pointer !== undefined && viewport.value?.hasPointerCapture(pointer)) viewport.value.releasePointerCapture(pointer)
}

function cancelCanvasGesture(event: PointerEvent) {
  if (link.value?.pointer === event.pointerId) cancelLink()
  if (marquee.value?.pointer === event.pointerId) cancelMarquee()
}

watch(() => props.editable, editable => { if (!editable) cancelLink() })
watch(() => props.graph.nodes, (graphNodes, previous) => {
  const present = new Set(graphNodes.map(node => node.id))
  for (const id of offsets.keys()) if (!present.has(id)) offsets.delete(id)
  const changed = graphNodes.length !== previous.length || graphNodes.some((node, index) => {
    const other = previous[index]
    return !other || node.id !== other.id || node.x !== other.x || node.y !== other.y
  })
  if (autoFit && changed) fit()
}, { flush: 'post' })
watch(() => props.insets, (insets, previous) => {
  const grew = insets.top > previous.top || insets.right > previous.right
    || insets.bottom > previous.bottom || insets.left > previous.left
  if (autoFit && grew) fit()
}, { flush: 'post' })

onMounted(() => {
  const box = viewport.value!
  select(box).call(behavior).on('dblclick.zoom', null)
  observer = new ResizeObserver(() => { if (autoFit) fit() })
  observer.observe(box)
  fit()
})

onUnmounted(() => {
  observer?.disconnect()
  if (viewport.value) select(viewport.value).on('.zoom', null)
})
</script>

<template>
  <div class="canvas-frame" :style="{ '--canvas-tools-bottom': insets.bottom + 'px' }">
    <div ref="viewport" class="canvas-viewport" :class="{ linking: link, selecting: marquee, 'dragging-node': drag?.moved }"
      :aria-label="t('Task dependency canvas', '任务依赖画布')"
      :title="t('Hold Shift and drag the background to select tasks.', '按住 Shift 拖动画布背景可框选任务。')"
      @pointerdown="startMarquee" @pointermove="moveCanvasGesture" @pointerup="endCanvasGesture"
      @pointercancel="cancelCanvasGesture" @lostpointercapture="cancelCanvasGesture"
      @keydown.esc="cancelLink(); cancelMarquee()">
      <div class="canvas-sheet" :style="{ transform: sheetTransform, width: sheet.width + 'px', height: sheet.height + 'px' }">
        <svg class="edge-layer" :width="sheet.width" :height="sheet.height"
          :viewBox="[sheet.x, sheet.y, sheet.width, sheet.height].join(' ')" aria-hidden="true">
          <defs>
            <marker id="tother-edge-arrow" markerWidth="8" markerHeight="8" refX="8" refY="4" orient="auto" markerUnits="userSpaceOnUse">
              <path class="edge-arrow" d="M0,0 L8,4 L0,8 Z" />
            </marker>
          </defs>
          <g v-for="{ edge, path } in paths" :key="edge.id" :data-edge-id="edge.id">
            <path :d="path" class="dependency-edge" marker-end="url(#tother-edge-arrow)"
              :class="{ 'edge-active': edge.from === selected || edge.to === selected || edge.id === selectedEdge }" />
            <path v-if="editable && edge.from !== goalNode && edge.to !== reportNode"
              :d="path" class="edge-hit" data-link-control @click.stop="emit('selectEdge', edge)" />
          </g>
          <path v-if="linkPath" :d="linkPath" class="connection-preview" />
        </svg>
        <div v-for="node in nodes" :key="node.id" class="graph-node"
          :data-node-id="node.id" :class="{ 'node-neighbor': related.has(node.id), 'node-terminal': !node.taskKey,
            'node-dragging': drag?.nodeId === node.id && drag.moved }"
          :style="{ left: (node.x - sheet.x) + 'px', top: (node.y - sheet.y) + 'px', width: nodeWidth + 'px', height: nodeHeight + 'px' }">
          <button type="button" class="node-button" :aria-pressed="selected === node.id || boxed.has(node.id)"
            :title="labels[node.id]?.title" @click="selectNode($event, node.id)" @pointerdown="startDrag($event, node)"
            @pointermove="moveDrag" @pointerup="finishDrag" @pointercancel="finishDrag" @lostpointercapture="finishDrag">
            <span class="node-label">
              <span class="node-owner">{{ labels[node.id]?.owner }}</span>
              <strong>{{ labels[node.id]?.title }}</strong>
            </span>
            <span v-if="labels[node.id]?.state" class="node-meta" :data-tone="labels[node.id]?.tone">
              <span class="node-dot" aria-hidden="true"></span><span>{{ labels[node.id]?.state }}</span>
              <span v-if="labels[node.id]?.review" class="node-review" :title="labels[node.id]?.review">{{ labels[node.id]?.review }}</span>
              <span v-if="labels[node.id]?.elapsed" class="node-elapsed">{{ labels[node.id]?.elapsed }}</span>
            </span>
          </button>
          <template v-if="editable && node.taskKey">
            <span class="node-port input-port" :data-input-key="node.taskKey" data-link-control
              :title="t('Dependency input', '上游输入')"></span>
            <span class="node-port output-port" data-link-control :data-output-key="node.taskKey"
              :title="t('Drag to a downstream task', '拖到下游任务以建立依赖')"
              @pointerdown.stop="startLink($event, node.taskKey)"></span>
          </template>
        </div>
        <div v-if="selectionBox" class="canvas-selection" :style="{
          left: (selectionBox.x - sheet.x) + 'px', top: (selectionBox.y - sheet.y) + 'px',
          width: selectionBox.width + 'px', height: selectionBox.height + 'px',
        }" aria-hidden="true"></div>
      </div>
    </div>
    <div class="canvas-tools" :aria-label="t('Canvas zoom', '画布缩放')">
      <button type="button" :aria-label="t('Zoom out', '缩小画布')" @click="scaleBy(0.8)">−</button>
      <span>{{ Math.round(transform.k * 100) }}%</span>
      <button type="button" :aria-label="t('Zoom in', '放大画布')" @click="scaleBy(1.25)">+</button>
      <button type="button" class="fit-button" @click="fit">{{ t('Fit', '适应视图') }}</button>
      <button type="button" class="fit-button" @click="relayout">{{ t('Re-layout', '重排') }}</button>
    </div>
  </div>
</template>

<style scoped>
.canvas-frame {
  flex: 1;
  min-width: 0;
  min-height: 0;
  position: relative;
  isolation: isolate;
}
.canvas-viewport { position: absolute; inset: 0; overflow: hidden; touch-action: none; cursor: grab; }
.canvas-viewport:active { cursor: grabbing; }
.canvas-viewport.linking, .canvas-viewport.selecting { cursor: crosshair; }
.canvas-viewport.dragging-node { user-select: none; }
.canvas-selection { position: absolute; border: 1px solid var(--accent-ink); background: color-mix(in srgb, var(--accent-wash) 45%, transparent); pointer-events: none; }
.canvas-sheet { position: absolute; inset: 0 auto auto 0; transform-origin: 0 0; }
.edge-layer { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; pointer-events: none; }
.dependency-edge, .connection-preview {
  fill: none;
  stroke: var(--muted);
  stroke-width: 1.6;
  stroke-linecap: round;
  stroke-linejoin: round;
  vector-effect: non-scaling-stroke;
}
.edge-arrow { fill: var(--muted); fill: context-stroke; }
.dependency-edge.edge-active, .connection-preview { stroke: var(--accent-ink); stroke-width: 2.25; }
.connection-preview { stroke-dasharray: 6 4; }
.edge-hit { fill: none; stroke: transparent; stroke-width: 12; vector-effect: non-scaling-stroke; pointer-events: stroke; cursor: pointer; }
.graph-node { position: absolute; }
.node-button {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 4px;
  width: 100%;
  height: 100%;
  padding: 10px 12px;
  border: 1px solid var(--strong-line);
  border-radius: 10px;
  background: var(--surface);
  color: var(--ink);
  text-align: start;
  user-select: none;
  cursor: grab;
}
.node-button:hover, .node-neighbor .node-button { border-color: var(--accent); }
.node-button[aria-pressed="true"] { border-color: var(--accent-ink); box-shadow: 0 0 0 1px var(--accent-ink); }
.node-terminal .node-button { background: color-mix(in srgb, var(--surface) 70%, var(--accent-wash)); }
.node-dragging { z-index: 1; }
.node-dragging .node-button { cursor: grabbing; }
.node-label { display: grid; gap: 3px; min-width: 0; }
.node-owner { color: var(--muted); font-size: var(--type-xs); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.node-label strong { overflow: hidden; overflow-wrap: anywhere; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; font-size: var(--type-body); line-height: 1.3; }
.node-meta { display: flex; gap: 5px; align-items: center; color: var(--muted); font-size: var(--type-xs); white-space: nowrap; }
.node-dot { inline-size: 6px; block-size: 6px; border: 1px solid currentColor; border-radius: 50%; flex: none; }
[data-tone="active"] .node-dot, [data-tone="positive"] .node-dot, [data-tone="error"] .node-dot { background: currentColor; }
[data-tone="active"] { color: var(--accent-ink); }
[data-tone="positive"] { color: color-mix(in srgb, var(--ink) 68%, var(--leaf)); }
[data-tone="warning"] { color: color-mix(in srgb, var(--ink) 68%, var(--copper)); }
[data-tone="error"] { color: var(--danger-ink); }
.node-review { min-width: 0; overflow: hidden; text-overflow: ellipsis; border-inline-start: 1px solid var(--line); padding-inline-start: 5px; color: var(--muted); }
.node-elapsed { margin-inline-start: auto; font-variant-numeric: tabular-nums; color: var(--muted); }
.node-port {
  position: absolute;
  top: 50%;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: 2px solid var(--accent-ink);
  background: var(--surface);
  translate: 0 -50%;
  cursor: crosshair;
}
.node-port::after { content: ''; position: absolute; inset: -8px; }
.input-port { left: -6px; }
.output-port { right: -6px; }
.canvas-tools {
  position: absolute;
  inset: auto 12px var(--canvas-tools-bottom, 150px) auto;
  display: flex;
  align-items: center;
  gap: 3px;
  padding: 2px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface);
  font-size: var(--type-sm);
}
.canvas-tools button { min-width: 32px; min-height: 32px; border-radius: calc(var(--radius) - 2px); }
.canvas-tools button:hover { background: var(--neutral); }
.canvas-tools span { min-width: 36px; text-align: center; font-variant-numeric: tabular-nums; color: var(--muted); }
.fit-button { padding-inline: 8px; }
</style>
