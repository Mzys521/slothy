<script lang="ts">
import { reactive } from 'vue'
import type { draftFromRun as storedDraftShape } from './workbench'

const windowDrafts = reactive(new Map<string, { draft: ReturnType<typeof storedDraftShape>; original: string }>())
</script>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import CopyMessage from '../CopyMessage.vue'
import MarkdownText from '../MarkdownText.vue'
import EnvironmentContext from '../monitor/EnvironmentContext.vue'
import { t } from '../preferences'
import FloatingCard from './FloatingCard.vue'
import TotherCanvas from './TotherCanvas.vue'
import TotherPlan from './TotherPlan.vue'
import TotherTask from './TotherTask.vue'
import { reviewStates, runStates, taskStates, type Agent, type DraftUpdate, type Run, type RunAction,
  type Task, type TaskAction, type TaskDraft } from './api'
import { canResumeRun, connectionIssue, draftFromRun, goalNode, layoutRun, reportNode, taskNode,
  validDraft, type GraphEdge, type NodeLabel } from './workbench'

const props = defineProps<{
  run: Run
  runs: Run[]
  agents: Agent[]
  workspaceId: string
  workspace: string
  directory: string
  activeRunId?: string
  busy: boolean
  readingOptions: boolean
  settingsOpen: boolean
  pollingError: boolean
  bottomInset: number
  decide: (run: Run, action: RunAction, draft?: DraftUpdate) => Promise<Run>
  act: (run: Run, task: Task, action: TaskAction, agentId?: string) => Promise<Run>
}>()
const emit = defineEmits<{ selectRun: [id: string]; inspect: []; topInset: [value: number] }>()

const root = ref<HTMLElement>()
const overlay = ref<HTMLElement>()
const notices = ref<HTMLElement>()
const overlayEnd = ref(114)
const noticesHeight = ref(0)
const inspector = ref<InstanceType<typeof FloatingCard>>()
const inspectorToggle = ref<HTMLButtonElement>()
const inspectorOpen = ref(false)
const view = ref<'canvas' | 'list'>('canvas')
const selected = ref(goalNode)
const selectedEdge = ref<GraphEdge>()
const error = ref('')
let restoreFocus: HTMLElement | undefined
let resize: ResizeObserver | undefined

const cacheKey = computed(() => JSON.stringify([props.workspaceId, props.run.session_id, props.run.id]))
const entry = computed(() => windowDrafts.get(cacheKey.value))
const pending = computed(() => props.run.status === 'draft' || props.run.status === 'planning')
const editAvailable = computed(() => props.run.mode === 'review' && props.run.status === 'draft' && props.run.tasks.length > 0)
const conflict = computed(() => !!entry.value && (!editAvailable.value || entry.value.draft.revision !== props.run.revision))
const draft = computed(() => editAvailable.value ? entry.value?.draft : undefined)
const dirty = computed(() => !!entry.value && JSON.stringify(entry.value.draft) !== entry.value.original)
const editable = computed(() => !!draft.value && !conflict.value && !props.busy)
const canSave = computed(() => editable.value && dirty.value && !!draft.value && validDraft(draft.value, props.run, props.agents))
const resumable = computed(() => canResumeRun(props.run, props.agents))
const anotherActive = computed(() => Boolean(props.activeRunId && props.activeRunId !== props.run.id))
const returned = computed(() => props.run.tasks.filter(task => task.status === 'completed').length)
const draftAgents = computed(() => props.agents.filter(agent => agent.credential_ready && draft.value?.agent_ids.includes(agent.id)))
const tasks = computed(() => draft.value?.tasks ?? props.run.tasks)
const graph = computed(() => layoutRun(tasks.value))
const canvasVisible = computed(() => view.value === 'canvas' && !!graph.value && tasks.value.length > 0)
const detailsVisible = computed(() => inspectorOpen.value && !props.settingsOpen)
const topInset = computed(() => Math.max(120, overlayEnd.value + noticesHeight.value + 12))
const insets = computed(() => ({ top: topInset.value, right: 24, bottom: props.bottomInset, left: 24 }))

const items = computed(() => tasks.value.map((task, index) => {
  const runtime = draft.value ? undefined : props.run.tasks[index]
  const id = graph.value ? taskNode(task.key) : runtime ? 'history:' + runtime.id : 'draft:' + index
  return { id, task, runtime, label: taskLabel(task, runtime) }
}))
const current = computed(() => items.value.find(item => item.id === selected.value))
const inspectorTitle = computed(() => current.value ? t('Task details', '任务详情')
  : selected.value === reportNode ? t('Run report', '汇总报告') : t('Run overview', '本轮概览'))
const labels = computed<Record<string, NodeLabel>>(() => ({
  ...Object.fromEntries(items.value.map(item => [item.id, item.label])),
  [goalNode]: { title: t('Task objective', '任务目标'), owner: props.workspace, state: '', tone: 'idle' },
  [reportNode]: {
    title: t('Run report', '汇总报告'), owner: 'Slothy',
    state: props.run.result ? t('Available', '可查看') : props.run.finished_at
      ? t('No report', '暂无报告') : t('Pending', '待汇总'),
    tone: props.run.result ? 'positive' : 'idle',
  },
}))

function taskLabel(task: TaskDraft, runtime?: Task): NodeLabel {
  const title = task.title || t('Untitled task', '未命名任务')
  if (!runtime || pending.value) return {
    title,
    owner: props.agents.find(agent => agent.id === task.agent_id)?.name ?? t('Unassigned', '未指派'),
    state: t('Awaiting confirmation', '待确认'), tone: 'idle',
  }
  const state = runtime.status
  const tone = state === 'completed' ? 'positive' : state === 'failed' ? 'error'
    : ['blocked', 'unknown', 'waiting', 'interrupted'].includes(state) ? 'warning'
      : ['sending', 'working'].includes(state) ? 'active' : 'idle'
  const started = runtime.started_at ? Date.parse(runtime.started_at) : NaN
  const finished = runtime.finished_at ? Date.parse(runtime.finished_at) : NaN
  const duration = (finished - started) / 1000
  const elapsed = Number.isFinite(duration) && duration >= 0
    ? t(duration.toFixed(1) + 's', duration.toFixed(1) + ' 秒') : undefined
  return {
    title, owner: runtime.agent_name, state: t(...taskStates[state]), tone, elapsed,
    review: runtime.stale ? t('Upstream changed', '上游已失效')
      : state === 'completed' ? t(...reviewStates[runtime.review]) : undefined,
  }
}

function historyLabel(run: Run) {
  const date = new Date(run.created_at).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
  const title = Array.from(run.objective.replace(/\s+/g, ' ')).slice(0, 28).join('')
  return [date, t(...runStates[run.status]), title].join(' · ')
}

watch(items, value => {
  if (selected.value !== goalNode && selected.value !== reportNode && !value.some(item => item.id === selected.value)) {
    selected.value = goalNode
  }
})
watch(graph, value => {
  if (selectedEdge.value && !value?.edges.some(edge => edge.id === selectedEdge.value?.id)) selectedEdge.value = undefined
})
watch(topInset, value => emit('topInset', value), { immediate: true })

function openInspector(trigger: EventTarget | null = document.activeElement) {
  if (trigger instanceof HTMLElement && !trigger.closest('.run-inspector')) restoreFocus = trigger
  inspectorOpen.value = true
  emit('inspect')
  void nextTick(() => inspector.value?.focusTitle())
}

function selectNode(id: string, trigger?: EventTarget | null) {
  selected.value = id
  selectedEdge.value = undefined
  openInspector(trigger)
}

function selectDependency(key: string) {
  const item = items.value.find(entry => entry.task.key === key)
  if (item) selectNode(item.id)
}

function closeInspector() {
  inspectorOpen.value = false
  void nextTick(() => {
    const trigger = restoreFocus?.isConnected && restoreFocus.getClientRects().length
      ? restoreFocus : inspectorToggle.value
    trigger?.focus({ preventScroll: true })
  })
}

function startEdit() {
  const copy = draftFromRun(props.run)
  windowDrafts.set(cacheKey.value, { draft: copy, original: JSON.stringify(copy) })
  selectNode(goalNode)
}

function clearEdit() {
  windowDrafts.delete(cacheKey.value)
  selectedEdge.value = undefined
  error.value = ''
}

function addTask() {
  const copy = draft.value
  const agent = draftAgents.value[0]
  if (!editable.value || !copy || !agent || copy.tasks.length >= 6) return
  const key = 'task-' + crypto.randomUUID()
  copy.tasks.push({ key, title: '', instruction: '', agent_id: agent.id, depends_on: [], deliverable: 'text', reference_files: [] })
  selectNode(taskNode(key))
}

function removeTask(key: string) {
  const copy = draft.value
  if (!editable.value || !copy || copy.tasks.length <= 1) return
  copy.tasks = copy.tasks.filter(task => task.key !== key)
  for (const task of copy.tasks) task.depends_on = task.depends_on.filter(parent => parent !== key)
  if (selected.value === taskNode(key)) selectNode(goalNode)
  error.value = ''
}

function setDependency(from: string, to: string, enabled = true) {
  const copy = draft.value
  if (!editable.value || !copy) return
  const target = copy.tasks.find(task => task.key === to)
  if (!target) return
  const issue = enabled ? connectionIssue(copy.tasks, from, to) : null
  if (issue) {
    const labels: Record<typeof issue, [string, string]> = {
      missing: ['Select two available tasks.', '请选择两个有效任务。'],
      self: ['A task cannot depend on itself.', '任务不能依赖自身。'],
      duplicate: ['This dependency already exists.', '这条依赖已存在。'],
      cycle: ['This dependency would create a cycle.', '这条连线会形成循环依赖。'],
    }
    error.value = t(...labels[issue])
    return
  }
  target.depends_on = enabled ? [...target.depends_on, from] : target.depends_on.filter(key => key !== from)
  selectedEdge.value = undefined
  error.value = ''
}

function deleteEdge() {
  const edge = selectedEdge.value
  if (!edge) return
  setDependency(edge.from.slice('task:'.length), edge.to.slice('task:'.length), false)
}

async function perform(action: RunAction, payload?: DraftUpdate) {
  const id = cacheKey.value
  error.value = ''
  try {
    await props.decide(props.run, action, payload)
    if (action !== 'resume') windowDrafts.delete(id)
    selectedEdge.value = undefined
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('Could not update the run.', '未能更新本轮运行。')
  }
}

function saveDraft() {
  if (canSave.value && draft.value) void perform('draft', JSON.parse(JSON.stringify(draft.value)) as DraftUpdate)
}

function switchMode() {
  const run = props.run
  void perform('draft', {
    revision: run.revision, mode: run.mode === 'review' ? 'quick' : 'review',
    objective: run.objective, acceptance: run.acceptance, agent_ids: [...run.agent_ids],
  })
}

function download() {
  const run = props.run
  if (!run.result) return
  const url = URL.createObjectURL(new Blob([run.result], { type: 'text/markdown;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'tother-' + run.id.slice(0, 8) + '.md'
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

onMounted(() => {
  if (!overlay.value || !notices.value || !root.value) return
  const measure = () => {
    if (overlay.value) overlayEnd.value = overlay.value.offsetTop + overlay.value.offsetHeight
    if (notices.value) noticesHeight.value = notices.value.offsetHeight
  }
  resize = new ResizeObserver(measure)
  for (const element of [root.value, overlay.value, notices.value]) resize.observe(element)
  measure()
})
onUnmounted(() => resize?.disconnect())
</script>

<template>
  <section ref="root" class="run-workbench" :class="{ 'run-has-canvas': canvasVisible }" :data-run-id="run.id"
    :style="{ '--run-controls-end': overlayEnd + 'px', '--run-content-top': topInset + 'px' }"
    :aria-label="t('Tother run workbench', 'Tother 运行工作台')">
    <div ref="overlay" class="run-overlay">
      <header class="run-header">
        <div class="run-heading">
          <div class="run-meta">
            <span class="run-state" :data-state="run.status" role="status">{{ t(...runStates[run.status]) }}</span>
            <span v-if="run.tasks.length">{{ t('Returned', '已回传') }} {{ returned }}/{{ run.tasks.length }}</span>
          </div>
          <h2 :title="run.objective">{{ run.objective }}</h2>
        </div>
        <div class="run-header-actions">
          <label class="run-history">
            <span>{{ t('Run history', '运行历史') }}</span>
            <select :value="run.id" @change="emit('selectRun', ($event.target as HTMLSelectElement).value)">
              <option v-for="item in [...runs].reverse()" :key="item.id" :value="item.id">{{ historyLabel(item) }}</option>
            </select>
          </label>
          <button v-if="run.status === 'draft'" type="button" class="accent-button"
            :disabled="busy || readingOptions || dirty || conflict" @click="perform('approve')">{{ t('Confirm dispatch', '确认派发') }}</button>
          <button v-else-if="resumable" type="button" class="accent-button" :disabled="busy || anotherActive"
            :title="anotherActive ? t('Finish the active run first.', '请先完成当前运行。') : undefined"
            @click="perform('resume')">{{ t('Resume run', '继续执行') }}</button>
        </div>
      </header>

      <div class="run-toolbar">
        <div v-if="tasks.length" class="run-view-toggle" role="group" :aria-label="t('Run view', '运行视图')">
          <button type="button" :aria-pressed="canvasVisible" :disabled="!graph" @click="view = 'canvas'">{{ t('Canvas', '画布') }}</button>
          <button type="button" :aria-pressed="!canvasVisible" @click="view = 'list'">{{ t('List', '列表') }}</button>
        </div>
        <button v-if="editAvailable && !entry" type="button" class="quiet-button" :disabled="busy" @click="startEdit">{{ t('Edit plan', '编辑计划') }}</button>
        <template v-if="entry && !conflict">
          <button type="button" class="quiet-button" :disabled="!editable || !draftAgents.length || tasks.length >= 6"
            @click="addTask">{{ t('+ Task', '＋ 添加任务') }}</button>
          <button v-if="selectedEdge" type="button" class="quiet-button" :disabled="!editable"
            @click="deleteEdge">{{ t('Remove dependency', '移除连线') }}</button>
          <button type="button" class="outline-button" :disabled="!canSave" @click="saveDraft">{{ t('Save draft', '保存草稿') }}</button>
          <button type="button" class="quiet-button" :disabled="busy" @click="clearEdit">{{ dirty
            ? t('Discard edits', '放弃编辑') : t('Close editor', '结束编辑') }}</button>
          <span v-if="dirty" class="edit-indicator" role="status">{{ t('Unsaved changes', '有未保存的更改') }}</span>
        </template>
        <template v-if="pending">
          <button v-if="!entry" type="button" class="quiet-button" :disabled="busy" @click="switchMode">
            {{ run.mode === 'review' ? t('Dispatch by objective', '改为按目标派发') : t('Generate full plan', '生成完整分工') }}
          </button>
          <button type="button" class="quiet-button" :disabled="busy || dirty || conflict"
            @click="perform('discard')">{{ t('Discard plan', '放弃计划') }}</button>
        </template>
        <button ref="inspectorToggle" type="button" class="quiet-button inspector-toggle" :aria-expanded="detailsVisible"
          @click="detailsVisible ? closeInspector() : openInspector($event.currentTarget)">{{ t('Details', '详情') }}</button>
      </div>
    </div>

    <div ref="notices" class="run-notices">
      <div v-if="conflict" class="run-notice" role="alert">
        <span>{{ t('The saved run changed. Your local edits are still available here.',
          '服务端运行已更新，本地编辑仍保存在此窗口。') }}</span>
        <button type="button" class="text-link" :disabled="busy" @click="clearEdit">{{ t('Load latest version', '载入最新版本') }}</button>
      </div>
      <p v-if="error || run.error || run.planning_error" class="run-notice run-error" role="alert">{{ error || run.error || run.planning_error }}</p>
      <p v-if="pollingError" class="run-notice" role="status">{{ t('Status refresh failed. Reconnecting…', '状态刷新失败，正在重连…') }}</p>
    </div>

    <div class="run-body">
      <div class="run-main">
        <TotherCanvas v-if="graph && tasks.length" v-show="canvasVisible" :graph="graph" :labels="labels"
          :selected="selected" :selected-edge="selectedEdge?.id ?? ''" :editable="editable" :insets="insets"
          @select="selectNode" @select-edge="selectedEdge = $event" @connect="setDependency" />
        <div v-if="!canvasVisible && items.length" class="run-list">
          <p v-if="!graph" class="muted">{{ t('This run is shown as a list because its dependency data is incomplete.', '这轮的依赖数据不完整，已显示任务列表。') }}</p>
          <ol :aria-label="t('Tasks in this run', '本轮任务')">
            <li v-for="item in items" :key="item.id">
              <button type="button" class="task-row" :data-task-row="item.id" :aria-pressed="selected === item.id"
                @click="selectNode(item.id, $event.currentTarget)">
                <span class="row-title"><strong>{{ item.label.title }}</strong><small>{{ item.label.owner }}</small></span>
                <span class="row-state" :data-tone="item.label.tone">
                  <span class="row-dot" aria-hidden="true"></span>{{ item.label.state }}
                </span>
                <small v-if="item.label.review" class="row-review">{{ item.label.review }}</small>
                <small v-if="item.label.elapsed" class="row-duration">{{ item.label.elapsed }}</small>
              </button>
            </li>
          </ol>
        </div>
        <div v-if="!items.length" class="run-empty" role="status">
          <p v-if="run.status === 'planning' || run.status === 'running'">{{ t('Slothy is splitting the objective into tasks…', 'Slothy 正在拆分目标…') }}</p>
          <p v-else-if="run.mode === 'quick' && run.status === 'draft'">{{ t('Confirm the objective and participants to generate and dispatch tasks.', '确认目标与参与者后，Slothy 将拆分并派发任务。') }}</p>
          <p v-else>{{ t('This run has no task plan.', '本轮暂无任务计划。') }}</p>
        </div>
      </div>

      <div v-if="detailsVisible" class="inspector-space">
        <FloatingCard ref="inspector" class="run-inspector" :title="inspectorTitle" :storage-key="cacheKey"
          :close-label="t('Close details', '关闭详情')" @close="closeInspector">
          <TotherTask v-if="current?.runtime && !pending" :key="current.runtime.id" :run="run" :task="current.runtime"
            :agents="agents" :busy="busy" :act="act" @dependency="selectDependency" />
          <div v-else-if="selected === reportNode" class="run-overview">
            <template v-if="run.result">
              <MarkdownText :text="run.result" />
              <div class="report-actions">
                <CopyMessage :text="run.result" />
                <button type="button" class="text-link" @click="download">{{ t('Save Markdown', '保存 Markdown') }}</button>
              </div>
            </template>
            <p v-else class="muted">{{ run.error || t('The run has no report yet.', '本轮暂无汇总报告。') }}</p>
          </div>
          <TotherPlan v-else-if="draft" :draft="draft" :run="run" :task="current?.task" :agents="agents"
            :disabled="!editable" @dependency="setDependency" @remove="removeTask" />
          <div v-else-if="current" class="run-overview">
            <strong>{{ current.label.title }}</strong>
            <small class="muted">{{ current.label.owner }}</small>
            <MarkdownText :text="current.task.instruction" />
            <div v-if="current.task.depends_on.length" class="overview-links">
              <span>{{ t('Upstream', '上游依赖') }}</span>
              <button v-for="key in new Set(current.task.depends_on)" :key="key" type="button" class="text-link" @click="selectDependency(key)">
                {{ tasks.find(task => task.key === key)?.title ?? key }}
              </button>
            </div>
            <p v-if="(current.task.reference_files ?? run.reference_files).length" class="objective-text muted">
              {{ t('Reference files', '参考文件') }} · {{ (current.task.reference_files ?? run.reference_files).join(' · ') }}
            </p>
            <p v-if="current.task.deliverable === 'files'" class="muted">{{ t('File proposal', '文件变更提案') }}</p>
          </div>
          <div v-else class="run-overview">
            <MarkdownText :text="run.objective" />
            <div v-if="run.acceptance">
              <h4>{{ t('Acceptance criteria', '验收标准') }}</h4>
              <MarkdownText :text="run.acceptance" />
            </div>
            <EnvironmentContext :workspace="workspace" :directory="directory" />
            <div>
              <h4>{{ t('Participants', '参与 Agent') }}</h4>
              <p>{{ run.agent_ids.map(id => agents.find(agent => agent.id === id)?.name ?? id).join(' · ') }}</p>
            </div>
            <p v-if="run.reference_files.length" class="objective-text muted">{{ t('Reference files', '参考文件') }} · {{ run.reference_files.join(' · ') }}</p>
            <p v-if="run.file_changes" class="muted">{{ t('Staged file proposals enabled', '允许暂存文件变更提案') }}</p>
            <button v-if="run.result" type="button" class="text-link" @click="selectNode(reportNode)">{{ t('Open report', '打开汇总报告') }}</button>
          </div>
        </FloatingCard>
      </div>
    </div>
  </section>
</template>

<style scoped>
.run-workbench {
  position: relative;
  min-width: 0;
  min-height: 0;
  container: tother-workbench / inline-size;
  font-size: var(--type-body);
}
.run-overlay {
  position: absolute;
  z-index: 2;
  inset: var(--tother-run-top, 58px) 12px auto;
  border: 1px solid var(--line);
  border-radius: var(--radius-surface);
  background: var(--surface);
}
@supports (backdrop-filter: blur(1px)) {
  .run-overlay { background: color-mix(in srgb, var(--surface) 88%, transparent); backdrop-filter: blur(12px); }
}
.run-header { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 7px 12px; border-bottom: 1px solid var(--line); }
.run-heading { min-width: 0; flex: 1; display: grid; gap: 4px; }
.run-heading h2 { margin: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-size: var(--type-section); font-weight: 650; line-height: 1.35; }
.run-meta, .run-header-actions, .run-toolbar, .report-actions, .overview-links { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 10px; }
.run-meta, .edit-indicator { font-size: var(--type-sm); color: var(--muted); }
.run-state { display: inline-flex; align-items: center; gap: 5px; color: var(--ink); font-weight: 650; }
.run-state::before, .row-dot { content: ''; width: 7px; height: 7px; border: 1px solid currentColor; border-radius: 50%; flex: none; }
.run-state:is([data-state="running"], [data-state="completed"])::before { background: currentColor; }
.run-state:is([data-state="interrupted"], [data-state="partial"]) { color: color-mix(in srgb, var(--ink) 65%, var(--copper)); }
.run-state[data-state="failed"] { color: var(--danger-ink); }
.run-history { display: grid; gap: 2px; color: var(--muted); font-size: var(--type-sm); }
.run-history select { width: min(232px, 31cqw); min-height: 32px; padding: 4px 7px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--canvas); color: var(--ink); text-overflow: ellipsis; }
.run-header-actions { flex: none; justify-content: flex-end; }
.run-toolbar { padding: 4px 8px; min-height: 39px; gap: 3px 6px; }
.run-toolbar button { padding-inline: 8px; min-height: 32px; }
.run-view-toggle { display: flex; border: 1px solid var(--line); border-radius: var(--radius); padding: 1px; }
.run-view-toggle button { border-radius: calc(var(--radius) - 2px); }
.run-view-toggle button[aria-pressed="true"] { color: var(--accent-ink); background: var(--accent-wash); }
.inspector-toggle { margin-inline-start: auto; }
.run-notices {
  position: absolute;
  z-index: 2;
  top: calc(var(--run-controls-end) + 5px);
  left: 50%;
  translate: -50%;
  display: grid;
  gap: 4px;
  inline-size: max-content;
  max-inline-size: calc(100% - 24px);
  max-block-size: min(84px, 15%);
  overflow: auto;
  pointer-events: none;
}
.run-notice { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin: 0; padding: 6px 10px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface); overflow-wrap: anywhere; pointer-events: auto; }
.run-error { color: var(--danger-ink); white-space: pre-wrap; display: block; }
.run-body { position: absolute; inset: 0; display: flex; min-width: 0; min-height: 0; }
.run-main { display: flex; flex: 1; min-width: 0; min-height: 0; }
.run-list, .run-empty {
  flex: 1;
  min-width: 0;
  overflow: auto;
  padding: var(--run-content-top) 12px var(--tother-dock-inset, 150px);
  scroll-padding-block: var(--run-content-top) var(--tother-dock-inset, 150px);
}
.run-empty { display: grid; align-items: start; padding-inline: 22px; color: var(--muted); }
.run-list ol { list-style: none; margin: 0; padding: 0; }
.task-row { display: flex; width: 100%; align-items: center; flex-wrap: wrap; gap: 5px 14px; min-height: 56px; padding: 8px 10px; border-bottom: 1px solid var(--line); background: var(--surface); text-align: start; }
.task-row:hover, .task-row[aria-pressed="true"] { background: var(--accent-wash); }
.row-title { display: grid; gap: 2px; flex: 1 1 160px; min-width: 0; overflow-wrap: anywhere; }
.row-title small, .row-duration, .row-review { color: var(--muted); }
.row-state { display: inline-flex; align-items: center; gap: 5px; flex: none; }
.row-state:is([data-tone="active"],[data-tone="positive"],[data-tone="error"]) .row-dot { background: currentColor; }
.row-state[data-tone="error"] { color: var(--danger-ink); }
.row-state[data-tone="warning"] { color: color-mix(in srgb, var(--ink) 65%, var(--copper)); }
.row-duration { font-variant-numeric: tabular-nums; }
.inspector-space { position: absolute; z-index: 3; inset: var(--run-content-top) 0 var(--tother-dock-inset, 150px); pointer-events: none; }
.run-has-canvas .inspector-space { inset-block-end: calc(var(--tother-card-bottom, 194px) - 8px); }
.run-overview { display: grid; grid-template-columns: minmax(0, 1fr); gap: 9px; overflow-wrap: anywhere; }
.run-overview h4, .run-overview p { margin: 0; }
.run-overview h4 { font-size: var(--type-sm); color: var(--muted); margin-bottom: 4px; }
.objective-text { white-space: pre-wrap; overflow-wrap: anywhere; }
.overview-links { align-items: baseline; }
.report-actions { justify-content: flex-end; }
@media (max-height: 600px) {
  .run-header { padding: 5px 10px; }
  .run-heading { gap: 2px; }
  .run-meta { line-height: 1.3; }
  .run-history { display: flex; align-items: center; gap: 6px; }
  .run-history select { width: min(190px, 29cqw); }
  .run-toolbar { min-height: 36px; padding-block: 2px; }
}
@container tother-workbench (width < 570px) {
  .run-header { flex-wrap: wrap; gap: 5px 8px; }
  .run-heading { flex: 1 0 min(145px, 100%); }
  .run-header-actions { flex: 0 1 auto; min-width: 0; max-width: 100%; justify-content: flex-start; }
  .run-history { display: flex; align-items: center; gap: 6px; }
  .run-history select { width: min(175px, 36cqw); }
  .run-toolbar { gap: 4px; }
}
</style>
