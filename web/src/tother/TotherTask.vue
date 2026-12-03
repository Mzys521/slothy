<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import MarkdownText from '../MarkdownText.vue'
import { t } from '../preferences'
import TotherDispatch from './TotherDispatch.vue'
import { fileStates, reviewStates, taskPath, taskStates, totherRequest,
  type Agent, type ChangePreview, type Run, type Task, type TaskAction } from './api'

const props = defineProps<{
  run: Run
  task: Task
  agents: Agent[]
  busy: boolean
  act: (run: Run, task: Task, action: TaskAction, agentId?: string) => Promise<Run>
}>()
const emit = defineEmits<{ dependency: [key: string] }>()
type DetailTab = 'input' | 'output' | 'attempts'
type ConfirmAction = 'restore' | 'reject' | 'skip' | 'cancel'
const tabs: { id: DetailTab; label: [string, string] }[] = [
  { id: 'input', label: ['Input', '输入'] },
  { id: 'output', label: ['Output', '输出'] },
  { id: 'attempts', label: ['Attempts', '尝试记录'] },
]
const tab = ref<DetailTab>(props.task.result || props.task.files.length ? 'output' : 'input')
const preview = ref<ChangePreview>()
const showChanges = ref(false)
const history = ref<Task[]>()
const error = ref('')
const loading = ref(false)
const confirmation = ref<ConfirmAction>()
const assignment = ref('')
let readRequest: AbortController | undefined
let closed = false

const attempt = computed(() => props.task.attempt_id ?? props.task.id)
const eligible = computed(() => props.task.status === 'completed' && !props.task.stale && props.task.review !== 'rejected')
const canRetry = computed(() => ['failed', 'skipped', 'canceled'].includes(props.task.status)
  || props.task.status === 'interrupted' && !props.task.dispatch && !props.task.remote_task_id
  || props.task.status === 'completed' && (props.task.stale || props.task.review === 'rejected'))
const canCheck = computed(() => props.task.remote_task_id && ['interrupted', 'waiting', 'unknown'].includes(props.task.status))
const canStop = computed(() => props.task.remote_task_id && ['working', 'waiting', 'interrupted'].includes(props.task.status))
const peers = computed(() => props.agents.filter(agent => agent.credential_ready && props.run.agent_ids.includes(agent.id)))
const readyToApply = computed(() => eligible.value && preview.value && ['pending', 'restored', 'applying'].includes(preview.value.state))
const readyToRestore = computed(() => preview.value && ['applied', 'applying', 'restoring'].includes(preview.value.state))
const canReview = computed(() => !props.task.files.length
  || !!preview.value && ['pending', 'restored'].includes(preview.value.state))

watch(attempt, () => {
  readRequest?.abort()
  showChanges.value = false
  preview.value = undefined
  history.value = undefined
  confirmation.value = undefined
  assignment.value = ''
  tab.value = 'input'
})

onUnmounted(() => {
  closed = true
  readRequest?.abort()
})

function failure(cause: unknown) {
  error.value = cause instanceof Error ? cause.message : t('Subtask operation failed.', '子任务操作失败。')
}

async function readDetail(kind: 'changes' | 'attempts', keepError = false) {
  readRequest?.abort()
  const controller = new AbortController()
  readRequest = controller
  loading.value = true
  if (!keepError) error.value = ''
  const path = taskPath(props.run, props.task) + '/' + kind
  try {
    if (kind === 'changes') {
      const result = await totherRequest<ChangePreview>(path, 'GET', undefined, controller.signal)
      if (!controller.signal.aborted) {
        preview.value = result
        showChanges.value = true
      }
    } else {
      const result = await totherRequest<Task[]>(path, 'GET', undefined, controller.signal)
      if (!controller.signal.aborted) history.value = result
    }
  } catch (cause) {
    if (!controller.signal.aborted && !keepError) failure(cause)
  } finally {
    if (readRequest === controller) {
      readRequest = undefined
      loading.value = false
    }
  }
}

function selectTab(id: DetailTab) {
  tab.value = id
  if (id === 'attempts' && !history.value) void readDetail('attempts')
}

function inspectFiles() {
  if (showChanges.value) showChanges.value = false
  else void readDetail('changes')
}

async function perform(action: TaskAction) {
  if (props.busy || loading.value) return
  const currentAttempt = attempt.value
  error.value = ''
  confirmation.value = undefined
  let failed = false
  try {
    await props.act(props.run, props.task, action, action === 'retry' ? assignment.value || undefined : undefined)
  } catch (cause) {
    failed = true
    if (!closed && attempt.value === currentAttempt) failure(cause)
  }
  if (!closed && attempt.value === currentAttempt && showChanges.value && (action === 'apply' || action === 'restore')) {
    await readDetail('changes', failed)
  }
}

function time(value: string | null) {
  return value ? new Date(value).toLocaleString() : '—'
}
</script>

<template>
  <article class="task-detail">
    <header class="detail-title">
      <small>{{ task.agent_name }}</small>
      <h3>{{ task.title }}</h3>
      <div class="task-actions">
        <span class="monitor-badge">{{ t(...taskStates[task.status]) }}</span>
        <span v-if="task.status === 'completed'" class="monitor-badge">{{ t(...reviewStates[task.review]) }}</span>
        <span v-if="task.stale" class="monitor-badge">{{ t('Upstream version returned', '依赖版本已退回') }}</span>
      </div>
    </header>

    <div v-if="task.depends_on.length" class="task-actions dependency-links">
      <span>{{ t('Upstream', '上游依赖') }}</span>
      <button v-for="key in new Set(task.depends_on)" :key="key" type="button" class="text-link" @click="emit('dependency', key)">
        {{ run.tasks.find(item => item.key === key)?.title ?? key }}
      </button>
    </div>
    <p v-if="task.error" class="task-error">{{ task.error }}</p>

    <div class="detail-tabs" role="group" :aria-label="t('Task detail view', '任务详情视图')">
      <button v-for="item in tabs" :key="item.id" type="button" :aria-pressed="tab === item.id" @click="selectTab(item.id)">
        {{ t(...item.label) }}
      </button>
    </div>

    <div v-if="tab === 'input'" class="detail-body">
      <MarkdownText :text="task.instruction" />
      <TotherDispatch v-if="task.dispatch" :context="task.dispatch" />
    </div>
    <div v-else-if="tab === 'output'" class="detail-body">
      <MarkdownText v-if="task.result" :text="task.result" />
      <p v-else-if="!task.files.length" class="muted">{{ t('This task has no returned output yet.', '此任务尚未回传输出。') }}</p>
      <div v-if="task.files.length" class="file-review">
        <button type="button" class="outline-button" :aria-expanded="showChanges" :disabled="loading || busy"
          @click="inspectFiles">{{ t('Review files', '审阅文件') }} · {{ task.files.length }}</button>
        <template v-if="showChanges && preview">
          <span class="monitor-badge">{{ t(...fileStates[preview.state]) }}</span>
          <details v-for="file in preview.files" :key="file.path" class="disclosure-surface file-diff">
            <summary>{{ file.path }}</summary>
            <pre>{{ file.diff }}</pre>
          </details>
          <div class="task-actions">
            <button v-if="readyToApply" type="button" class="accent-button" :disabled="busy || loading"
              @click="perform('apply')">{{ t('Confirm and apply', '确认并应用') }}</button>
            <button v-if="readyToRestore" type="button" class="text-link" :disabled="busy || loading"
              @click="confirmation = 'restore'">{{ t('Restore files', '恢复文件') }}</button>
          </div>
        </template>
      </div>
    </div>
    <div v-else class="detail-body">
      <dl class="attempt-times">
        <dt>{{ t('Current attempt', '本次尝试') }}</dt><dd><code>{{ attempt.slice(0, 8) }}</code></dd>
        <dt>{{ t('Started', '开始时间') }}</dt><dd>{{ time(task.started_at) }}</dd>
        <dt>{{ t('Finished', '完成时间') }}</dt><dd>{{ time(task.finished_at) }}</dd>
        <template v-if="task.remote_task_id">
          <dt>{{ t('Remote task', '远端任务') }}</dt><dd><code>{{ task.remote_task_id }}</code></dd>
        </template>
      </dl>
      <p v-if="loading" class="muted" role="status">{{ t('Loading attempts…', '正在读取尝试记录…') }}</p>
      <button v-else-if="!history" type="button" class="text-link" @click="readDetail('attempts')">{{ t('Reload attempts', '重新读取尝试记录') }}</button>
      <p v-else-if="!history.length" class="muted">{{ t('No previous attempts.', '暂无历史尝试。') }}</p>
      <ul v-else class="task-history">
        <li v-for="previous in history" :key="previous.attempt_id ?? previous.id">
          <details class="disclosure-surface">
            <summary>{{ previous.agent_name }} · {{ t(...taskStates[previous.status]) }} · <code>{{ (previous.attempt_id ?? previous.id).slice(0, 8) }}</code></summary>
            <small>{{ time(previous.started_at) }} → {{ time(previous.finished_at) }}</small>
            <p v-if="previous.error" class="task-error">{{ previous.error }}</p>
            <MarkdownText v-if="previous.result" :text="previous.result" />
            <TotherDispatch v-if="previous.dispatch" :context="previous.dispatch" />
          </details>
        </li>
      </ul>
    </div>

    <div class="task-actions">
      <button v-if="eligible && task.review === 'pending' && !task.files.length" type="button" class="text-link"
        :disabled="busy || loading" @click="perform('accept')">{{ t('Accept result', '通过验收') }}</button>
      <button v-if="task.status === 'completed' && task.review !== 'rejected' && canReview" type="button"
        class="text-link" :disabled="busy || loading" @click="confirmation = 'reject'">{{ t('Return for changes', '退回重做') }}</button>
      <template v-if="canRetry">
        <label v-if="peers.length > 1" class="retry-choice">
          <span>{{ t('Retry with', '重试时指派给') }}</span>
          <select v-model="assignment" :disabled="busy || loading">
            <option value="">{{ task.agent_name }}</option>
            <option v-for="agent in peers.filter(item => item.id !== task.agent_id)" :key="agent.id" :value="agent.id">{{ agent.name }}</option>
          </select>
        </label>
        <button type="button" class="text-link" :disabled="busy || loading" @click="perform('retry')">{{ t('Retry', '重试') }}</button>
      </template>
      <button v-if="['queued', 'blocked', 'failed', 'canceled'].includes(task.status)" type="button" class="text-link"
        :disabled="busy || loading" @click="confirmation = 'skip'">{{ t('Skip subtask', '跳过子任务') }}</button>
      <button v-if="canCheck" type="button" class="text-link" :disabled="busy || loading"
        @click="perform('check')">{{ t('Check remote status', '查询远端状态') }}</button>
      <button v-if="canStop" type="button" class="text-link" :disabled="busy || loading"
        @click="confirmation = 'cancel'">{{ t('Stop subtask', '停止子任务') }}</button>
    </div>
    <div v-if="confirmation" class="task-actions" role="group" :aria-label="t('Confirm operation', '确认操作')">
      <span>{{ { restore: t('Restore this subtask’s files?', '恢复这个子任务的文件？'),
        reject: t('Return this result and flag dependent versions?', '退回此结果并标记受影响的下游版本？'),
        skip: t('Skip this subtask?', '跳过这个子任务？'),
        cancel: t('Request cancellation?', '请求停止这个子任务？') }[confirmation] }}</span>
      <button type="button" class="text-link" :disabled="busy" @click="confirmation = undefined">{{ t('Back', '返回') }}</button>
      <button type="button" class="accent-button" :disabled="busy || loading" @click="perform(confirmation)">{{ t('Confirm', '确认') }}</button>
    </div>
    <p v-if="error" class="task-error" role="alert">{{ error }}</p>
  </article>
</template>

<style scoped>
.task-detail, .detail-body, .file-review, .task-history { display: grid; min-width: 0; gap: 10px; }
.detail-title { display: grid; gap: 4px; overflow-wrap: anywhere; }
.detail-title h3 { margin: 0; font-size: var(--type-reading); line-height: 1.4; }
.detail-title small, .dependency-links { color: var(--muted); }
.task-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 5px 10px; }
.task-actions:empty { display: none; }
.detail-tabs { display: flex; gap: 3px; border-bottom: 1px solid var(--line); }
.detail-tabs button { flex: 1; min-height: 34px; padding: 5px 7px; color: var(--muted); }
.detail-tabs button[aria-pressed="true"] { box-shadow: inset 0 -2px var(--accent-ink); color: var(--ink); }
.task-error { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; color: var(--danger-ink); }
.file-review { justify-items: start; }
.file-diff, .task-history details { padding: 8px 10px; max-width: 100%; min-width: 0; }
.file-diff { width: 100%; }
.file-diff summary, .task-history summary { overflow-wrap: anywhere; }
.file-diff pre { margin: 8px 0 0; max-height: 320px; overflow: auto; white-space: pre; }
.retry-choice { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; color: var(--muted); }
.retry-choice select { border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface); color: var(--ink); padding: 4px; }
.task-history { margin: 0; padding: 0; list-style: none; }
.attempt-times { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 5px 10px; margin: 0; }
.attempt-times dt { color: var(--muted); }
.attempt-times dd { margin: 0; overflow-wrap: anywhere; }
</style>
