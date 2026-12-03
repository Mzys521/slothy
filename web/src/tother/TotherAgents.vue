<script setup lang="ts">
import { computed, ref } from 'vue'
import ConnectorDialog from '../connectors/ConnectorDialog.vue'
import MonitorCard from '../monitor/MonitorCard.vue'
import { t } from '../preferences'
import { totherRequest, type Agent, type AgentCandidate } from './api'

const props = defineProps<{ agents: Agent[] }>()
const emit = defineEmits<{ close: []; saved: [Agent]; removed: [string] }>()
const editing = ref<string>()
const removal = ref<string>()
const name = ref('')
const url = ref('')
const token = ref('')
const busy = ref(false)
const error = ref('')
const candidates = ref<AgentCandidate[] | null>(null)
const install = ref<AgentCandidate>()
const customName = ref('')
const customRunner = ref<'exe' | 'node'>('exe')
const customExecutable = ref('')
const customArguments = ref('')
const argumentsList = computed(() => customArguments.value
  ? customArguments.value.replace(/\r?\n$/, '').split(/\r?\n/)
  : [])
const invalidArguments = computed(() => argumentsList.value.length > 8
  || argumentsList.value.some(argument => !argument || argument.length > 256 || /[\0\r\n]/.test(argument)))
const candidateGroups = computed(() => {
  const found = candidates.value ?? []
  return [
    { key: 'available', label: t('Available to connect', '可接入'), items: found.filter(canConnect) },
    { key: 'connected', label: t('Connected', '已接入'), items: found.filter(item => item.connected_id) },
    { key: 'unavailable', label: t('Unavailable', '暂不可用'), items: found.filter(item =>
      item.source !== 'unsupported' && !item.connected_id && item.unavailable_reason) },
    { key: 'unsupported', label: t('Detected but unsupported', '检测到但暂不支持'), items: found.filter(item =>
      item.source === 'unsupported') },
  ].filter(group => group.items.length)
})

function canConnect(candidate: AgentCandidate) {
  return candidate.source !== 'unsupported' && !candidate.connected_id && !candidate.unavailable_reason
}

function candidateReason(candidate: AgentCandidate) {
  if (candidate.source === 'unsupported') {
    return t(candidate.unavailable_reason ?? 'Detected on PATH. Add it as a custom ACP Agent if it supports ACP.',
      '已在 PATH 中检测到。如果该工具支持 ACP，可作为自定义 ACP Agent 添加。')
  }
  if (candidate.unavailable_reason === 'A supported ACP executable is unavailable.') {
    return t(candidate.unavailable_reason, 'ACP 启动文件或所需运行环境不可用。')
  }
  if (candidate.unavailable_reason === 'Node.js and npm are required for the adapter.') {
    return t(candidate.unavailable_reason, '安装适配器需要 Node.js 和 npm。')
  }
  return candidate.unavailable_reason
}

async function refreshCandidates() {
  candidates.value = await totherRequest<AgentCandidate[]>('/agents/local')
}

async function discover() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  install.value = undefined
  try {
    await refreshCandidates()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('Discovery failed.', '本机发现失败。')
  } finally {
    busy.value = false
  }
}

function updateCandidate(candidate: AgentCandidate) {
  const current = candidates.value ?? []
  candidates.value = current.some(item => item.id === candidate.id)
    ? current.map(item => item.id === candidate.id ? candidate : item)
    : [...current, candidate]
}

async function connectCandidate(candidate: AgentCandidate, consent = false) {
  const agent = await totherRequest<Agent>(
    '/agents/local/' + encodeURIComponent(candidate.id) + '/connect', 'POST',
    { install_adapter: consent },
  )
  updateCandidate({ ...candidate, connected_id: agent.id, install_required: false })
  install.value = undefined
  emit('saved', agent)
}

async function connect(candidate: AgentCandidate, consent = false) {
  if (busy.value || !canConnect(candidate)) return
  if (candidate.install_required && !consent) {
    install.value = candidate
    return
  }
  busy.value = true
  error.value = ''
  try {
    await connectCandidate(candidate, consent)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('Connection failed.', '连接失败。')
  } finally {
    busy.value = false
  }
}

async function addCustom() {
  if (busy.value || invalidArguments.value) return
  busy.value = true
  error.value = ''
  install.value = undefined
  try {
    const candidate = await totherRequest<AgentCandidate>('/agents/custom', 'POST', {
      name: customName.value.trim(),
      runner: customRunner.value,
      executable: customExecutable.value.trim(),
      arguments: argumentsList.value,
    })
    updateCandidate(candidate)
    customName.value = ''
    customExecutable.value = ''
    customArguments.value = ''
    await connectCandidate(candidate)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('Could not add the custom Agent.', '无法添加自定义 Agent。')
  } finally {
    busy.value = false
  }
}

async function removeCustom(candidate: AgentCandidate) {
  if (busy.value || candidate.origin !== 'custom' || candidate.connected_id) return
  busy.value = true
  error.value = ''
  try {
    await totherRequest<void>('/agents/custom/' + encodeURIComponent(candidate.id), 'DELETE')
    for (const agent of props.agents.filter(item => item.candidate_id === candidate.id)) emit('removed', agent.id)
    candidates.value = candidates.value?.filter(item => item.id !== candidate.id) ?? null
    removal.value = undefined
    await refreshCandidates()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('Could not remove the custom Agent.', '无法移除自定义 Agent。')
  } finally {
    busy.value = false
  }
}

function edit(agent?: Agent) {
  editing.value = agent?.id
  name.value = agent?.name ?? ''
  url.value = agent?.card_url ?? ''
  token.value = ''
  removal.value = undefined
  error.value = ''
}

async function save() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const path = editing.value ? '/agents/' + encodeURIComponent(editing.value) : '/agents'
    const agent = await totherRequest<Agent>(path, editing.value ? 'PUT' : 'POST', {
      name: name.value.trim(),
      card_url: url.value.trim(),
      bearer_token: token.value.trim() || null,
    })
    emit('saved', agent)
    edit()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('Could not save agent.', '无法保存 Agent。')
  } finally {
    busy.value = false
  }
}

async function remove(agent: Agent) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await totherRequest<void>('/agents/' + encodeURIComponent(agent.id), 'DELETE')
    emit('removed', agent.id)
    candidates.value = candidates.value?.filter(item => item.origin !== 'custom' || item.id !== agent.candidate_id)
      .map(item => item.connected_id === agent.id ? { ...item, connected_id: null } : item) ?? null
    if (editing.value === agent.id) edit()
    removal.value = undefined
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : t('Could not remove agent.', '无法移除 Agent。')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <ConnectorDialog :title="t('Manage agents', '管理 Agent')" :busy="busy" @close="emit('close')">
      <section class="local-discovery">
        <div class="discovery-heading">
          <h3>{{ t('Local agents', '本机 Agent') }}</h3>
          <button type="button" class="accent-button" :disabled="busy" @click="discover">
            {{ t('Discover local agents', '发现本机 Agent') }}
          </button>
        </div>
        <p v-if="busy" role="status" class="muted">{{ t('Checking connection…', '正在处理连接…') }}</p>
        <p v-if="candidates?.length === 0" class="muted">
          {{ t('No local agents found. You can still enter an Agent Card address below.',
            '未发现本机 Agent。你也可以在下方手填 Agent Card 地址。') }}
        </p>
        <section v-for="group in candidateGroups" :key="group.key" class="candidate-group">
          <h4>{{ group.label }}</h4>
          <ul class="agent-configurations candidate-list">
            <MonitorCard v-for="candidate in group.items" :key="candidate.id" as="li"
              :class="{ 'unsupported-candidate': candidate.source === 'unsupported' }">
              <div>
                <strong>{{ candidate.name }}</strong>
                <small v-if="candidate.source !== 'unsupported'">
                  {{ candidate.origin === 'custom' ? t('Custom ACP', '自定义 ACP')
                    : candidate.source === 'a2a' ? t('Native Agent Card', '原生 Agent Card') : t('ACP bridge', 'ACP 桥接') }}
                </small>
                <small v-if="candidate.detail || candidate.card_url">{{ candidate.detail || candidate.card_url }}</small>
                <small v-if="candidate.unavailable_reason">{{ candidateReason(candidate) }}</small>
                <small v-else-if="candidate.install_required">{{ t('Adapter required', '需要安装适配器') }}</small>
              </div>
              <button v-if="canConnect(candidate)" type="button" class="text-link" :disabled="busy"
                @click="connect(candidate)">{{ t('Connect', '接入') }}</button>
              <template v-if="candidate.origin === 'custom' && !candidate.connected_id">
                <template v-if="removal === candidate.id">
                  <button type="button" class="text-link" :disabled="busy"
                    @click="removeCustom(candidate)">{{ t('Confirm deletion', '确认删除') }}</button>
                  <button type="button" class="text-link" :disabled="busy"
                    @click="removal = undefined">{{ t('Cancel', '取消') }}</button>
                </template>
                <button v-else type="button" class="text-link" :disabled="busy"
                  @click="removal = candidate.id">{{ t('Delete', '删除') }}</button>
              </template>
            </MonitorCard>
          </ul>
        </section>
        <MonitorCard v-if="install" class="install-consent">
          <p>{{ t('Install the verified Codex ACP package in Slothy’s app data and test the connection?',
            '将校验后的 Codex ACP 适配器安装到 Slothy 应用数据目录，并测试连接。') }}</p>
          <button type="button" class="text-link" :disabled="busy" @click="install = undefined">{{ t('Cancel', '取消') }}</button>
          <button type="button" class="accent-button" :disabled="busy" @click="connect(install, true)">
            {{ t('Install and connect', '确认安装并接入') }}
          </button>
        </MonitorCard>
        <form class="connector-form custom-agent-form" @submit.prevent="addCustom">
          <h3>{{ t('Custom ACP Agent', '自定义 ACP Agent') }}</h3>
          <label>
            {{ t('Name', '名称') }}
            <input v-model="customName" required maxlength="80" :disabled="busy">
          </label>
          <label>
            {{ t('Entry type', '入口类型') }}
            <select v-model="customRunner" :disabled="busy">
              <option value="exe">{{ t('Executable', '可执行文件') }}</option>
              <option value="node">{{ t('Node script', 'Node 脚本') }}</option>
            </select>
          </label>
          <label>
            {{ t('Absolute path', '绝对路径') }}
            <input v-model="customExecutable" required maxlength="1024" :disabled="busy">
          </label>
          <label>
            {{ t('Arguments, one per line', '参数，每行一个') }}
            <textarea v-model="customArguments" rows="3" maxlength="2056" :disabled="busy"
              :aria-invalid="invalidArguments"
              :placeholder="t('Up to 8 arguments, 256 characters each', '最多 8 个参数，每个不超过 256 字符')"></textarea>
          </label>
          <p v-if="invalidArguments" class="agent-error" role="alert">
            {{ t('Enter up to 8 non-empty arguments, each with at most 256 characters.',
              '最多填写 8 个非空参数，每个不超过 256 字符。') }}
          </p>
          <footer class="connector-dialog-actions">
            <button type="submit" class="accent-button"
              :disabled="busy || invalidArguments || !customName.trim() || !customExecutable.trim()">
              {{ t('Test and add', '测试并添加') }}
            </button>
          </footer>
        </form>
        <p v-if="error" class="agent-error" role="alert">{{ error }}</p>
      </section>
      <ul v-if="props.agents.length" class="agent-configurations">
        <MonitorCard v-for="agent in props.agents" :key="agent.id" as="li">
          <div>
            <strong>{{ agent.name }}</strong>
            <small>{{ agent.local_profile ? t('Local ACP bridge', '本机 ACP 桥接') :
              agent.credential_ready ? agent.card_url : t('Re-enter bearer token', '需重新输入令牌') }}</small>
          </div>
          <button v-if="!agent.local_profile" type="button" class="text-link" :disabled="busy"
            @click="edit(agent)">{{ t('Edit', '编辑') }}</button>
          <template v-if="removal === agent.id">
            <button type="button" class="text-link" :disabled="busy" @click="remove(agent)">{{ t('Confirm removal', '确认移除') }}</button>
            <button type="button" class="text-link" :disabled="busy" @click="removal = undefined">{{ t('Cancel', '取消') }}</button>
          </template>
          <button v-else type="button" class="text-link" :disabled="busy" @click="removal = agent.id">{{ t('Remove', '移除') }}</button>
        </MonitorCard>
      </ul>
      <form class="connector-form" @submit.prevent="save">
        <h3>{{ editing ? t('Edit agent', '编辑 Agent') : t('Add an A2A agent', '添加 A2A Agent') }}</h3>
        <label>
          {{ t('Name', '名称') }}
          <input v-model="name" required maxlength="80" :disabled="busy">
        </label>
        <label>
          {{ t('Agent Card URL', 'Agent Card 地址') }}
          <input v-model="url" type="url" required maxlength="2048" :disabled="busy">
        </label>
        <label>
          {{ t('Bearer token (optional)', 'Bearer 令牌（可选）') }}
          <input v-model="token" type="password" autocomplete="off" maxlength="4096" :disabled="busy">
        </label>
        <p class="muted">
          {{ t('Save reads the Agent Card and checks A2A 1.0 JSON-RPC. Bearer tokens are kept for this app session.',
            '保存时读取 Agent Card，并检查 A2A 1.0 JSON-RPC 接口。令牌只保留在本次应用运行期间。') }}
        </p>
        <footer class="connector-dialog-actions">
          <button v-if="editing" type="button" class="text-link" :disabled="busy" @click="edit()">{{ t('New agent', '添加其他 Agent') }}</button>
          <button type="submit" class="accent-button" :disabled="busy">{{ busy ? t('Reading Agent Card…', '正在读取 Agent Card…') : t('Check and save', '检查并保存') }}</button>
        </footer>
      </form>
  </ConnectorDialog>
</template>

<style scoped>
.agent-configurations { display: grid; gap: 10px; padding: 16px 18px 0; margin: 0; list-style: none; }
.agent-configurations li { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 14px; }
.agent-configurations li div { flex: 1 1 180px; min-width: 0; overflow-wrap: anywhere; }
.agent-configurations small { display: block; color: var(--muted); }
.local-discovery { display: grid; gap: 10px; padding: 15px 18px 0; }
.discovery-heading, .install-consent { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.discovery-heading h3 { margin-inline-end: auto; }
.discovery-heading h3, .connector-form h3 { margin-block: 0; font-size: var(--type-section); }
.candidate-list { padding: 0; }
.candidate-group { display: grid; gap: 6px; }
.candidate-group h4 { margin: 0; color: var(--muted); font-size: var(--type-sm); font-weight: 600; }
.unsupported-candidate strong { color: var(--muted); }
.local-discovery p { margin: 0; overflow-wrap: anywhere; }
.install-consent p { flex: 1 1 220px; }
.custom-agent-form { padding: 8px 0 0; }
.custom-agent-form textarea {
  min-width: 0; padding: 8px 10px; border: 1px solid var(--line);
  border-radius: var(--radius); background: var(--surface); color: var(--ink); resize: vertical;
}
.connector-form p { margin: 0; font-size: var(--type-sm); overflow-wrap: anywhere; }
.agent-error { color: var(--danger-ink); }
</style>
