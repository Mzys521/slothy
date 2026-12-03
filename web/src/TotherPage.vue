<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ArrowUp, ChevronDown, Network, PanelRight, Plus, UsersRound } from 'lucide-vue-next'
import { workspaceDirectory, workspaceName, type ChatMode } from './chat'
import ComposerBox from './composer/ComposerBox.vue'
import ConversationModes from './composer/ConversationModes.vue'
import ConversationWelcome from './composer/ConversationWelcome.vue'
import { useModelSelection } from './composer/useModelSelection'
import EnvironmentContext from './monitor/EnvironmentContext.vue'
import MonitorCard from './monitor/MonitorCard.vue'
import MonitorPanel from './monitor/MonitorPanel.vue'
import { t } from './preferences'
import TotherAgentOptions from './tother/TotherAgentOptions.vue'
import TotherAgents from './tother/TotherAgents.vue'
import TotherRun from './tother/TotherRun.vue'
import TotherTaskOptions from './tother/TotherTaskOptions.vue'
import { canvasToolsSpace } from './tother/workbench'
import { awaitingUpdate, runPath, sessionPath, taskPath, taskStates, totherRequest,
  type Agent, type AgentSettings, type DraftUpdate, type PlanMode, type Run, type RunAction,
  type Session, type SessionDetail, type Task, type TaskAction } from './tother/api'

const props = defineProps<{ workspaceId: string; sessionId?: string }>()
const emit = defineEmits<{
  switchMode: [mode: ChatMode]
  selectSession: [workspaceId: string, id: string]
  sessionUpdated: [session: Session]
}>()

const agents = ref<Agent[]>([])
const session = ref<SessionDetail>()
const selectedSession = ref('')
const selectedRunId = ref('')
const selectedAgents = ref<string[]>([])
const agentSettings = ref<Record<string, AgentSettings>>({})
const readingAgents = ref(new Set<string>())
const objective = ref('')
const acceptance = ref('')
const referenceInput = ref('')
const fileChanges = ref(false)
const planMode = ref<PlanMode>('review')
const showAgents = ref(false)
const panelOpen = ref(false)
const panelTrigger = ref<HTMLButtonElement>()
const taskOptions = ref<InstanceType<typeof TotherTaskOptions>>()
const loading = ref(true)
const initialized = ref(false)
const busy = ref(false)
const error = ref('')
const pollingError = ref(false)
const page = ref<HTMLElement>()
const dock = ref<HTMLElement>()
const dockHeight = ref(0)
const compactDock = ref(false)
const runTopInset = ref(0)
const bottomInset = computed(() => compactDock.value
  ? Math.max(96, dockHeight.value + 20) : Math.max(150, dockHeight.value + 28))
const { model, models, selectedModel, reasoningEffort, setReasoningEffort, loadModels } = useModelSelection()
const latest = computed(() => session.value?.runs.at(-1))
const running = computed(() => session.value?.runs.find(run => awaitingUpdate(run)))
const selectedRun = computed(() => session.value?.runs.find(run => run.id === selectedRunId.value) ?? running.value ?? latest.value)
const activeRound = computed(() => running.value ?? (latest.value?.status === 'draft' ? latest.value : undefined))
const active = computed(() => !!activeRound.value)
const referenceFiles = computed(() => referenceInput.value.split(/\r?\n/).map(path => path.trim()).filter(Boolean))
const empty = computed(() => initialized.value && !loading.value && !session.value?.runs.length)
const selectedCount = computed(() => selectedAgents.value.length)
const participantLabel = computed(() => {
  const count = activeRound.value?.agent_ids.length ?? selectedCount.value
  if (!count) return t('Select agents', '选择 Agent')
  return t(count === 1 ? '1 agent' : count + ' agents', count + ' 个 Agent')
})
const composerDisabled = computed(() => !initialized.value || loading.value || busy.value || active.value)
const canPublish = computed(() => !composerDisabled.value
  && (!selectedSession.value || !!session.value) && !!objective.value.trim()
  && selectedCount.value > 0 && referenceFiles.value.length <= 12
  && !selectedAgents.value.some(id => readingAgents.value.has(id)))

let stopped = false
let selectionVersion = 0
let timer: number | undefined
let pollRequest: AbortController | undefined
let dockObserver: ResizeObserver | undefined
let panelOpener: HTMLButtonElement | undefined

function message(cause: unknown) {
  return cause instanceof Error ? cause.message : t('Tother request failed.', 'Tother 请求失败。')
}

function reportSession({ id, title, workspace_id, created_at, status }: Session) {
  emit('sessionUpdated', { id, title, workspace_id, created_at, status })
}

function showRun(run: Run, focus = false) {
  const current = session.value
  if (stopped || !current || current.id !== run.session_id) return
  const index = current.runs.findIndex(item => item.id === run.id)
  if (index < 0) current.runs.push(run)
  else current.runs[index] = run
  const status = running.value?.status ?? latest.value?.status ?? null
  if (current.status !== status) {
    current.status = status
    reportSession(current)
  }
  if (focus) selectedRunId.value = run.id
}

async function select(id: string) {
  const sessionChanged = id !== selectedSession.value
  const version = ++selectionVersion
  pollRequest?.abort()
  selectedSession.value = id
  selectedRunId.value = ''
  session.value = undefined
  pollingError.value = false
  loading.value = Boolean(id)
  error.value = ''
  if (sessionChanged) agentSettings.value = {}
  if (!id) return
  try {
    const result = await totherRequest<SessionDetail>(sessionPath(id))
    if (stopped || version !== selectionVersion) return
    if (result.workspace_id !== props.workspaceId) {
      throw new Error(t('This session belongs to another workspace.', '该会话属于其他工作区。'))
    }
    session.value = result
    reportSession(result)
    const last = result.runs.at(-1)
    if (last) {
      selectedRunId.value = (result.runs.find(awaitingUpdate) ?? last).id
      panelOpen.value = false
      selectedAgents.value = last.agent_ids.filter(id => agents.value.some(a => a.id === id && a.credential_ready))
      if (sessionChanged) {
        agentSettings.value = Object.fromEntries(Object.entries(last.agent_settings ?? {})
          .filter(([id]) => agents.value.some(agent => agent.id === id && agent.local_profile)))
      }
    }
  } catch (cause) {
    if (!stopped && version === selectionVersion) error.value = message(cause)
  } finally {
    if (!stopped && version === selectionVersion) loading.value = false
  }
}

async function initialize() {
  loading.value = true
  error.value = ''
  try {
    const [knownAgents, savedSessions] = await Promise.all([
      totherRequest<Agent[]>('/agents'),
      props.sessionId === undefined
        ? totherRequest<Session[]>('/sessions?workspace_id=' + encodeURIComponent(props.workspaceId))
        : Promise.resolve([]),
      loadModels(),
    ])
    if (stopped) return
    agents.value = knownAgents
    initialized.value = true
    const id = props.sessionId ?? savedSessions[0]?.id ?? ''
    void select(id)
    if (props.sessionId === undefined) emit('selectSession', props.workspaceId, id)
  } catch (cause) {
    if (stopped) return
    error.value = message(cause)
    loading.value = false
  }
}

watch(() => props.sessionId, id => {
  if (!initialized.value || (id ?? '') === selectedSession.value) return
  objective.value = ''
  resetOptions()
  void select(id ?? '')
})

async function poll() {
  if (stopped) return
  const target = running.value
  if (target && !busy.value && !loading.value) {
    const controller = new AbortController()
    pollRequest = controller
    try {
      const response = await totherRequest<Run>(runPath(target), 'GET', undefined, controller.signal)
      if (!stopped && !controller.signal.aborted && running.value?.id === target.id) {
        pollingError.value = false
        showRun(response)
      }
    } catch {
      if (!controller.signal.aborted && running.value?.id === target.id) pollingError.value = true
    } finally {
      if (pollRequest === controller) pollRequest = undefined
    }
  }
  if (!stopped) timer = window.setTimeout(() => void poll(), 1100)
}

onMounted(() => {
  if (dock.value && page.value) {
    dockObserver = new ResizeObserver(() => {
      dockHeight.value = dock.value?.offsetHeight ?? 0
      compactDock.value = window.innerHeight <= 600
    })
    dockObserver.observe(dock.value)
    dockObserver.observe(page.value)
  }
  void initialize()
  void poll()
})
onUnmounted(() => {
  stopped = true
  dockObserver?.disconnect()
  window.clearTimeout(timer)
  pollRequest?.abort()
})

function changeMode(mode: ChatMode | 'tother') {
  if (mode !== 'tother') emit('switchMode', mode)
}

function closeParticipants() {
  panelOpen.value = false
  const trigger = panelOpener?.isConnected && !panelOpener.disabled ? panelOpener : panelTrigger.value
  trigger?.focus({ preventScroll: true })
  panelOpener = undefined
}

function openParticipants(event: MouseEvent) {
  if (event.currentTarget instanceof HTMLButtonElement) panelOpener = event.currentTarget
  panelOpen.value = true
}

function toggleParticipants(event: MouseEvent) {
  if (panelOpen.value) panelOpen.value = false
  else openParticipants(event)
}

function openReferences(event: MouseEvent) {
  openParticipants(event)
  void nextTick(() => taskOptions.value?.focusReferences())
}

function onComposerKey(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault()
    void publish()
  }
}

function resetOptions() {
  acceptance.value = ''
  fileChanges.value = false
  referenceInput.value = ''
  planMode.value = 'review'
}

function captureAgentSettings(agentIds: string[]) {
  const settings: Record<string, AgentSettings> = {}
  for (const id of agentIds) {
    const choice = agentSettings.value[id]
    if (choice) settings[id] = { ...choice }
  }
  return settings
}

async function publish() {
  if (!canPublish.value) return
  busy.value = true
  error.value = ''
  const text = objective.value.trim()
  const agentIds = [...selectedAgents.value]
  const settings = captureAgentSettings(agentIds)
  const selection = selectionVersion
  const modelChoice = { model: model.value === 'auto' ? undefined : model.value, reasoning_effort: reasoningEffort.value }
  const options = {
    acceptance: acceptance.value.trim(), mode: planMode.value,
    file_changes: fileChanges.value, reference_files: [...referenceFiles.value],
  }
  let target = session.value
  try {
    if (!target) {
      const created = await totherRequest<Session>('/sessions', 'POST', {
        title: Array.from(text.replace(/\s+/g, ' ')).slice(0, 56).join(''),
        workspace_id: props.workspaceId,
      })
      target = { ...created, runs: [] }
      if (!stopped) {
        emit('sessionUpdated', created)
        if (selection === selectionVersion) {
          selectedSession.value = created.id
          session.value = target
          emit('selectSession', props.workspaceId, created.id)
        }
      }
    }
    const run = await totherRequest<Run>(sessionPath(target.id) + '/runs', 'POST', {
      objective: text, agent_ids: agentIds, agent_settings: settings, ...modelChoice, ...options,
    })
    if (!stopped && selection === selectionVersion) {
      showRun(run, true)
      panelOpen.value = false
      objective.value = ''
      resetOptions()
    }
  } catch (cause) {
    if (!stopped && selection === selectionVersion) {
      if (target) await select(target.id)
      if (!stopped && (!target || selectedSession.value === target.id)) error.value = message(cause)
    }
  } finally {
    busy.value = false
  }
}

function setTaskBusy(value: boolean) {
  busy.value = value
  if (value) pollRequest?.abort()
}

async function updateRun(run: Run, request: () => Promise<Run>): Promise<Run> {
  if (busy.value || selectedSession.value !== run.session_id) {
    throw new Error(t('Wait for the current operation to finish.', '请等待当前操作结束。'))
  }
  const version = selectionVersion
  setTaskBusy(true)
  try {
    const updated = await request()
    if (!stopped && version === selectionVersion) showRun(updated)
    return updated
  } catch (cause) {
    if (!stopped && version === selectionVersion) {
      try {
        const fresh = await totherRequest<Run>(runPath(run))
        if (!stopped && version === selectionVersion) showRun(fresh)
      } catch { /* The original request error is reported by the caller. */ }
    }
    throw cause
  } finally {
    setTaskBusy(false)
  }
}

function decide(run: Run, action: RunAction, draft?: DraftUpdate) {
  if (action === 'approve' && isReadingOptions(run)) {
    return Promise.reject(new Error(t('Wait for Agent options to load.', '请等待 Agent 选项加载完毕。')))
  }
  return updateRun(run, () => totherRequest<Run>(
    runPath(run) + '/' + action, action === 'draft' ? 'PUT' : 'POST',
    action === 'approve' ? { revision: run.revision, agent_settings: captureAgentSettings(run.agent_ids) } : draft,
  ))
}

function act(run: Run, task: Task, action: TaskAction, agentId?: string) {
  return updateRun(run, () => totherRequest<Run>(taskPath(run, task) + '/action', 'POST', {
    action, attempt: task.attempt_id ?? task.id, agent_id: agentId,
  }))
}

function agentSaved(agent: Agent) {
  if (!agent.local_profile) delete agentSettings.value[agent.id]
  const index = agents.value.findIndex(item => item.id === agent.id)
  if (index < 0) {
    agents.value.push(agent)
    if (selectedCount.value < 6) selectedAgents.value.push(agent.id)
  } else {
    agents.value[index] = agent
  }
}

function agentRemoved(id: string) {
  delete agentSettings.value[id]
  agents.value = agents.value.filter(agent => agent.id !== id)
  selectedAgents.value = selectedAgents.value.filter(selected => selected !== id)
}

function chooseAgentSettings(id: string, choice: AgentSettings) {
  if (choice.model === null && choice.reasoning_effort === null) delete agentSettings.value[id]
  else agentSettings.value[id] = choice
}

function agentReading(id: string, reading: boolean) {
  if (reading) readingAgents.value.add(id)
  else readingAgents.value.delete(id)
}

function isReadingOptions(run: Run) {
  return run.status === 'draft' && run.agent_ids.some(id => readingAgents.value.has(id))
}

function toggleAgent(id: string, selected: boolean) {
  if (selected) selectedAgents.value.push(id)
  else selectedAgents.value = selectedAgents.value.filter(agentId => agentId !== id)
}

function agentStatus(agent: Agent) {
  if (!agent.credential_ready) return agent.local_profile
    ? t('Reconnect local agent', '需要重新接入') : t('Token required', '需要令牌')
  const tasks = latest.value?.tasks.filter(item => item.agent_id === agent.id) ?? []
  const task = tasks.find(item => !item.finished_at) ?? tasks.at(-1)
  return task ? t(...taskStates[task.status]) : t('Available', '可选')
}
</script>

<template>
  <main ref="page" class="chat-page work-mode tother-page" :style="{
    '--tother-dock-inset': bottomInset + 'px',
    '--tother-canvas-tools-space': canvasToolsSpace + 'px',
    '--tother-drawer-start': (selectedRun && !loading ? runTopInset : 0) + 'px',
  }">
    <section class="conversation" aria-label="Tother">
      <header class="chat-header">
        <ConversationModes mode="tother" @select="changeMode" />
        <div class="chat-actions">
          <button ref="panelTrigger" type="button" class="chat-icon" :aria-expanded="panelOpen" aria-controls="tother-participants"
            :aria-label="t('Participants', '会话参与者')" :title="t('Participants', '会话参与者')" @click="toggleParticipants">
            <PanelRight aria-hidden="true" />
          </button>
        </div>
      </header>

      <div class="workbench-region">
        <p v-if="loading" class="voice-status" role="status">{{ t('Loading session…', '正在读取会话…') }}</p>
        <TotherRun v-else-if="session && selectedRun" :key="selectedRun.id" :run="selectedRun" :runs="session.runs"
          :workspace-id="workspaceId" :workspace="workspaceName(workspaceId)" :directory="workspaceDirectory(workspaceId)"
          :agents="agents" :busy="busy" :reading-options="isReadingOptions(selectedRun)"
          :active-run-id="activeRound?.id" :settings-open="panelOpen" :polling-error="pollingError"
          :bottom-inset="bottomInset" :decide="decide" :act="act"
          @select-run="selectedRunId = $event" @inspect="panelOpen = false" @top-inset="runTopInset = $event" />
      </div>

      <ConversationWelcome v-if="empty" class="tother-welcome"
        :title="t('What should we work on together?', '我们要一起完成什么？')" />
      <div ref="dock" class="composer-region">
        <p v-if="active" class="dock-status" role="status">
          {{ t('A run is in progress. Publish the next task when it finishes.', '本轮运行中，完成后可发布下一项任务。') }}
        </p>
        <div class="dock-box">
          <ComposerBox v-model="objective" v-model:model-id="model" :label="t('Task for Slothy', '给 Slothy 的任务')"
            :placeholder="t('Describe what you want the agents to accomplish together…', '描述你希望多个智能体共同完成的任务…')"
            :models="models" :selected-model="selectedModel" :reasoning-effort="reasoningEffort"
            :model-disabled="composerDisabled" @effort="setReasoningEffort"
            :input-attrs="{ maxlength: 6000, disabled: composerDisabled, onKeydown: onComposerKey }"
            :submit-label="t('Publish task', '发布任务')" @submit="publish">
            <div class="dock-actions">
              <button type="button" class="dock-add" :disabled="composerDisabled"
                :aria-label="t('Add reference files', '添加参考文件')" :title="t('Add reference files', '添加参考文件')"
                aria-controls="tother-participants" @click="openReferences">
                <Plus aria-hidden="true" />
              </button>
              <label class="dock-mode">
                <Network class="dock-mode-icon" aria-hidden="true" />
                <select :value="activeRound?.mode ?? planMode" :disabled="composerDisabled"
                  :aria-label="t('Dispatch mode', '派发方式')"
                  @change="planMode = ($event.target as HTMLSelectElement).value as PlanMode">
                  <option value="review">{{ t('Auto collaboration', '自动协作') }}</option>
                  <option value="quick">{{ t('Dispatch by objective', '按目标派发') }}</option>
                </select>
                <ChevronDown class="dock-mode-chevron" aria-hidden="true" />
              </label>
              <button type="button" class="dock-agents" :aria-expanded="panelOpen" aria-controls="tother-participants"
                :title="t('Participants', '会话参与者')" @click="toggleParticipants">
                <UsersRound aria-hidden="true" />
                <span>{{ participantLabel }}</span>
              </button>
            </div>
            <template #submit>
              <button type="submit" class="dock-send" :disabled="!canPublish"
                :aria-label="t('Publish task', '发布任务')" :title="t('Publish task', '发布任务')">
                <ArrowUp aria-hidden="true" />
              </button>
            </template>
          </ComposerBox>
        </div>
      </div>
      <p v-if="error" class="page-error voice-status" role="alert">
        {{ error }}
        <button v-if="!initialized || (selectedSession && !session)" type="button" class="text-link"
          @click="initialized ? select(selectedSession) : initialize()">{{ t('Retry', '重试') }}</button>
      </p>
    </section>

    <MonitorPanel v-if="panelOpen" id="tother-participants" class="tother-participants" :title="t('Participants', '会话参与者')"
      :close-label="t('Close participants', '关闭会话参与者')" @close="closeParticipants">
      <template #actions>
        <button type="button" class="monitor-link" :disabled="!initialized || busy" @click="showAgents = true">{{ t('Manage agents', '管理 Agent') }}</button>
      </template>
      <div class="monitor-content participants-content">
        <EnvironmentContext :workspace="workspaceName(workspaceId)" :directory="workspaceDirectory(workspaceId)" />
        <TotherTaskOptions ref="taskOptions" v-model:mode="planMode" v-model:acceptance="acceptance" v-model:file-changes="fileChanges"
          v-model:references="referenceInput" :round="activeRound"
          :disabled="composerDisabled" :too-many-references="referenceFiles.length > 12" />
        <MonitorCard class="participant-card">
          <h3>Slothy</h3>
          <span class="monitor-badge">{{ t('Coordinator', '任务编排') }}</span>
        </MonitorCard>
        <fieldset v-if="agents.length" class="participant-list" :disabled="loading || busy">
          <legend class="monitor-caption">{{ t('Select agents for the task', '选择本轮 Agent') }}</legend>
          <MonitorCard v-for="agent in agents" :key="agent.id" class="agent-participant">
            <label class="participant-card">
              <input type="checkbox" :checked="(activeRound?.agent_ids ?? selectedAgents).includes(agent.id)"
                :disabled="active || !agent.credential_ready || (selectedCount >= 6 && !selectedAgents.includes(agent.id))"
                @change="toggleAgent(agent.id, ($event.target as HTMLInputElement).checked)">
              <strong>{{ agent.name }}</strong>
              <span class="monitor-badge">{{ agentStatus(agent) }}</span>
            </label>
            <TotherAgentOptions :key="selectedSession + ':' + agent.id" :agent="agent"
              :selection="agentSettings[agent.id]"
              :disabled="!initialized || loading || busy || activeRound?.status === 'running'
                || (!!activeRound && !activeRound.agent_ids.includes(agent.id))"
              @change="chooseAgentSettings(agent.id, $event)" @reading="agentReading(agent.id, $event)" />
          </MonitorCard>
        </fieldset>
        <MonitorCard v-else-if="initialized" class="monitor-muted">
          {{ t('Add an A2A agent to publish a task.', '添加 A2A Agent 后即可发布任务。') }}
        </MonitorCard>
      </div>
    </MonitorPanel>

    <TotherAgents v-if="showAgents" class="tother-agents-dialog" :agents="agents"
      @close="showAgents = false" @saved="agentSaved" @removed="agentRemoved" />
  </main>
</template>

<style scoped>
.tother-page {
  --tother-run-top: 58px;
  --tother-card-bottom: max(150px, calc(var(--tother-dock-inset) + var(--tother-canvas-tools-space)));
  overflow: hidden;
  isolation: isolate;
}
.tother-page .conversation { position: absolute; inset: 0; }
.workbench-region {
  position: absolute;
  inset: 0;
  margin: 0;
  display: grid;
  min-width: 0;
  min-height: 0;
  background-color: var(--canvas);
  background-image: radial-gradient(circle, color-mix(in srgb, var(--muted) 28%, transparent) .85px, transparent 1px);
  background-size: 18px 18px;
}
.workbench-region > .voice-status { place-self: center; margin: 0 16px; }
.tother-page .chat-header {
  position: absolute;
  z-index: 2;
  inset: 0 0 auto;
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 50px;
  padding: 6px 12px;
  pointer-events: none;
}
.chat-header > * { pointer-events: auto; }
.tother-page .chat-actions { position: absolute; inset: 7px 12px auto auto; }
.chat-actions .chat-icon { background: var(--neutral); }
.chat-actions .chat-icon:hover, .chat-actions .chat-icon[aria-expanded="true"] { color: var(--accent-ink); background: var(--accent-wash); }
.page-error {
  position: absolute;
  z-index: 2;
  inset: auto 12px var(--tother-dock-inset);
  width: fit-content;
  max-width: calc(100% - 24px);
  margin: 0 auto;
  padding: 7px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--danger-ink);
}
.tother-welcome {
  position: absolute;
  inset: min(42%, calc(100% - var(--tother-dock-inset) - 60px)) 16px auto;
  translate: 0 -50%;
  margin: 0;
  pointer-events: none;
}
.tother-page .composer-region {
  position: absolute;
  z-index: 4;
  inset: auto 0 0;
  width: min(920px, calc(100% - 28px));
  margin: 0 auto 14px;
  pointer-events: none;
}
.dock-box {
  --dock-surface: color-mix(in srgb, var(--surface) 95%, var(--accent));
  border: 1px solid color-mix(in srgb, var(--line) 76%, var(--ink));
  border-radius: clamp(16px, 2.7cqw, 28px);
  background: var(--dock-surface);
  box-shadow: 0 8px 24px color-mix(in srgb, var(--ink) 12%, transparent);
  pointer-events: auto;
}
.chat-header { background: var(--surface); }
@supports (backdrop-filter: blur(1px)) {
  .chat-header { background: color-mix(in srgb, var(--surface) 84%, transparent); backdrop-filter: blur(12px); }
  .dock-box { background: color-mix(in srgb, var(--dock-surface) 95%, transparent); backdrop-filter: blur(14px); }
}
.tother-page .dock-box :deep(.composer) {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 9px;
  align-items: start;
  padding: 12px clamp(10px, 1.8cqw, 17px) 11px;
  border-radius: inherit;
  background: transparent;
}
.tother-page .dock-box :deep(.composer textarea) {
  min-height: clamp(55px, 9vh, 76px);
  max-height: min(145px, 20vh);
  overflow: auto;
  padding: 5px 6px;
  line-height: 1.55;
}
.tother-page .dock-box :deep(.composer-actions) { display: flex; min-width: 0; flex-wrap: wrap; gap: 6px 9px; }
.dock-box :deep(.model-picker) { margin-inline-start: auto; }
.dock-box :deep(.model-trigger) { min-height: 36px; max-width: min(30cqw, 252px); font-size: var(--type-body); }
.dock-box :deep(.model-popup) { border: 1px solid var(--line); box-shadow: 0 8px 22px color-mix(in srgb, var(--ink) 15%, transparent); }
.dock-actions, .dock-add, .dock-agents { display: flex; align-items: center; }
.dock-actions { min-width: 0; flex-wrap: wrap; gap: 5px 8px; }
.dock-add, .dock-mode select, .dock-agents { min-height: 38px; border-radius: var(--radius); }
.dock-add { justify-content: center; width: 34px; flex: none; color: var(--muted); }
.dock-agents { min-width: 0; padding-inline: 8px; gap: 6px; color: var(--muted); }
.dock-agents[aria-expanded="true"] { background: var(--accent-wash); color: var(--accent-ink); }
.dock-add:hover:not(:disabled), .dock-agents:hover { background: var(--neutral); color: var(--ink); }
.dock-add svg, .dock-agents svg { width: 17px; height: 17px; }
.dock-mode { position: relative; display: inline-flex; min-width: 0; max-width: 100%; align-items: center; }
.dock-mode select {
  appearance: none;
  max-width: 100%;
  padding: 4px 29px 4px 34px;
  background: var(--neutral);
  color: var(--ink);
  cursor: pointer;
  text-overflow: ellipsis;
}
.dock-mode select:not(:disabled):hover { background: var(--accent-wash); }
.dock-mode option { background: var(--surface); color: var(--ink); }
.dock-mode svg { position: absolute; pointer-events: none; }
.dock-mode-icon { inset-inline-start: 10px; width: 16px; height: 16px; color: var(--accent-ink); }
.dock-mode-chevron { inset-inline-end: 9px; width: 15px; height: 15px; color: var(--muted); }
.dock-send {
  display: grid;
  place-items: center;
  flex: none;
  width: 42px;
  height: 42px;
  border-radius: 14px;
  background: var(--accent);
  color: light-dark(var(--ink), var(--canvas));
}
@supports (color: contrast-color(red)) {
  .dock-send { color: contrast-color(var(--accent)); }
}
.dock-send:hover:not(:disabled) { filter: brightness(1.08); }
.dock-send:disabled { background: var(--accent-wash); color: var(--accent-ink); }
.dock-status {
  width: fit-content;
  max-width: 100%;
  margin: 0 auto 5px;
  padding: 4px 9px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--muted);
  text-align: center;
  font-size: var(--type-sm);
}
.tother-page > .tother-participants {
  position: absolute;
  z-index: 5;
  inset-block: max(var(--tother-drawer-start), var(--tother-run-top)) var(--tother-dock-inset);
  inset-inline-end: 6px;
  width: min(var(--panel-width, 480px), calc(100% - 12px));
  max-width: none;
  margin: 0;
  background: var(--surface);
  box-shadow: 0 8px 24px color-mix(in srgb, var(--ink) 15%, transparent);
}
.tother-page:has(.run-has-canvas) > .tother-participants { inset-block-end: var(--tother-card-bottom); }
.tother-agents-dialog { z-index: 6; }
@container workspace (width < 600px) {
  .tother-page { --tother-run-top: 96px; }
}
@container conversation (width < 600px) {
  .tother-page .chat-header {
    flex-wrap: wrap;
    justify-content: flex-start;
    gap: 3px 8px;
    padding-inline-start: var(--workspace-control-space, 58px);
  }
  .tother-page .chat-actions { position: static; margin-inline-start: auto; }
  .tother-page .composer-region { width: calc(100% - 16px); margin-bottom: 8px; }
}
@media (max-width: 760px) {
  .tother-page { margin-block-start: calc(-1 * var(--workspace-control-space, 58px)); }
}
@media (max-height: 600px) {
  .tother-page .dock-box :deep(.composer) { gap: 2px; padding: 4px 9px; }
  .tother-page .dock-box :deep(.composer textarea) { min-height: 28px; max-height: 16vh; padding-block: 3px; }
  .dock-add, .dock-mode select, .dock-agents, .dock-box :deep(.model-trigger) { min-height: 32px; }
  .dock-send { width: 34px; height: 34px; border-radius: 11px; }
  .dock-status { margin-bottom: 3px; padding-block: 2px; }
}
@media (prefers-reduced-motion: reduce) {
  .tother-page .composer-region, .dock-box, .tother-welcome { transition: none; }
}
.participants-content, .participant-list { display: grid; align-content: start; gap: 10px; }
.participant-list { padding: 0; margin: 0; min-inline-size: 0; border: 0; }
.participant-list legend { margin-bottom: 8px; }
.agent-participant { display: grid; gap: 8px; min-width: 0; }
.participant-card { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; overflow-wrap: anywhere; }
.participant-card h3 { margin: 0; font-size: var(--type-body); }
.participant-card input { margin: 0; accent-color: var(--accent-ink); }
.participant-card .monitor-badge { margin-inline-start: auto; }
.voice-status { overflow-wrap: anywhere; }
</style>
