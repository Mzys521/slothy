<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { t } from '../preferences'
import { ApiError } from '../workApi'
import { totherRequest, type Agent, type AgentOptions, type AgentSettings,
  type AgentSetting, type AgentSettingValue } from './api'

const props = defineProps<{ agent: Agent; selection?: AgentSettings; disabled: boolean }>()
const emit = defineEmits<{ change: [AgentSettings]; reading: [boolean] }>()
const disclosure = ref<HTMLDetailsElement>()
const modelMenu = ref<HTMLDetailsElement>()
const options = ref<AgentOptions>()
const loading = ref(false)
const error = ref('')
const model = computed(() => props.selection?.model ?? null)
const effort = computed(() => props.selection?.reasoning_effort ?? null)
const settingGroups = computed(() => {
  const groups = new Map<string | null, AgentSettingValue[]>()
  for (const option of options.value?.model?.options ?? []) {
    const group = groups.get(option.group) ?? []
    group.push(option)
    groups.set(option.group, group)
  }
  return [...groups]
})
const effortMissing = computed(() => options.value && effort.value !== null
  && !options.value.reasoning_effort?.options.some(item => item.value === effort.value))
let request: AbortController | undefined

function setReading(value: boolean) {
  if (loading.value === value) return
  loading.value = value
  emit('reading', value)
}

function label(field: AgentSetting, value: string | null) {
  const id = value ?? field.current_value
  return field.options.find(item => item.value === id)?.name ?? id
}

function defaultLabel(field: AgentSetting, value: string | null) {
  const current = label(field, value)
  return current ? t('Agent default', 'Agent 默认') + ' · ' + current : t('Agent default', 'Agent 默认')
}

async function load(nextModel: string | null = model.value, changeModel = false) {
  if (!props.agent.local_profile || !props.agent.credential_ready) return
  request?.abort()
  const controller = new AbortController()
  request = controller
  setReading(true)
  error.value = ''
  try {
    const route = '/agents/' + encodeURIComponent(props.agent.id) + '/options'
    const result = await totherRequest<AgentOptions>(route, 'POST', { model: nextModel }, controller.signal)
    if (controller.signal.aborted) return
    options.value = result
    if (changeModel) emit('change', { model: nextModel, reasoning_effort: null })
  } catch (cause) {
    if (!controller.signal.aborted) {
      if (cause instanceof ApiError && cause.code === 'AGENT_AUTH_REQUIRED') {
        error.value = t('Sign in through the Agent, then retry.', '请先在该 Agent 中完成登录，再点重试。')
      } else {
        error.value = cause instanceof Error ? cause.message : t('Could not read Agent options.', '无法读取 Agent 配置。')
      }
    }
  } finally {
    if (request === controller) {
      request = undefined
      setReading(false)
    }
  }
}

function toggle() {
  if (disclosure.value?.open && !options.value && !loading.value && !error.value) void load()
}

function chooseModel(value: string | null) {
  if (modelMenu.value) {
    modelMenu.value.open = false
    modelMenu.value.querySelector('summary')?.focus()
  }
  if (value !== model.value) void load(value, true)
}

function chooseEffort(value: string | null) {
  emit('change', { model: model.value, reasoning_effort: value })
}

watch([() => props.agent.id, () => props.agent.revision, () => props.agent.credential_ready], () => {
  request?.abort()
  request = undefined
  setReading(false)
  options.value = undefined
  error.value = ''
  toggle()
})
onBeforeUnmount(() => {
  request?.abort()
  setReading(false)
})
</script>

<template>
  <p v-if="!agent.local_profile" class="agent-option-status">
    {{ t('Uses the model settings provided by the A2A service.', '模型和思考档位由该 A2A 服务配置。') }}
  </p>
  <details v-else class="agent-options disclosure-surface" ref="disclosure" @toggle="toggle">
    <summary>{{ t('Model and thinking level', '模型与思考档位') }}</summary>
    <p v-if="loading" class="agent-option-status" role="status">{{ t('Reading options from the Agent…', '正在读取 Agent 配置…') }}</p>
    <p v-else-if="!agent.credential_ready" class="agent-option-status">{{ t('Reconnect the local Agent.', '请重新接入本机 Agent。') }}</p>
    <div v-if="error" class="option-error" role="alert">
      <p>{{ error }}</p>
      <button type="button" class="text-link" :disabled="loading" @click="load()">{{ t('Retry', '重试') }}</button>
      <button v-if="model !== null || effort !== null" type="button" class="text-link" :disabled="disabled || loading"
        @click="load(null, true)">{{ t('Use Agent defaults', '使用 Agent 默认配置') }}</button>
    </div>
    <template v-if="options">
      <details v-if="options.model" ref="modelMenu" class="model-options disclosure-surface">
        <summary>
          <span>{{ t('Model', '模型') }}</span>
          <strong>{{ model === null ? defaultLabel(options.model, null) : label(options.model, model) }}</strong>
        </summary>
        <div class="model-choices">
          <button type="button" class="quiet-button" :aria-pressed="model === null" :disabled="disabled || loading"
            @click="chooseModel(null)">{{ t('Agent default', 'Agent 默认') }}</button>
          <template v-for="([group, values], index) in settingGroups" :key="index">
            <p v-if="group" class="agent-option-status">{{ group }}</p>
            <button v-for="option in values" :key="option.value" type="button" class="quiet-button"
              :disabled="disabled || loading" :aria-pressed="model === option.value" :title="option.description ?? undefined"
              @click="chooseModel(option.value)">{{ option.name }}</button>
          </template>
        </div>
      </details>
      <fieldset v-if="options.reasoning_effort" class="effort-options" :disabled="disabled || loading">
        <legend>{{ t('Thinking level', '思考档位') }}</legend>
        <div>
          <button type="button" class="quiet-button" :aria-pressed="effort === null"
            @click="chooseEffort(null)">{{ defaultLabel(options.reasoning_effort, null) }}</button>
          <button v-for="option in options.reasoning_effort.options" :key="option.value" type="button"
            class="quiet-button" :aria-pressed="effort === option.value" :title="option.description ?? undefined"
            @click="chooseEffort(option.value)">{{ option.name }}</button>
        </div>
      </fieldset>
      <p v-else-if="options.model" class="agent-option-status">
        {{ t('This model uses its default thinking level.', '此模型使用 Agent 默认思考档位。') }}
      </p>
      <p v-if="effortMissing" class="agent-option-status">
        {{ t('The saved thinking level is no longer offered.', '原思考档位已不在候选中。') }}
        <button type="button" class="text-link" :disabled="disabled || loading"
          @click="chooseEffort(null)">{{ t('Use Agent default', '使用 Agent 默认') }}</button>
      </p>
      <p v-if="!options.model && !options.reasoning_effort" class="agent-option-status">
        {{ t('The Agent supplies default model settings for this session.', '此会话使用 Agent 提供的默认模型配置。') }}
      </p>
      <button type="button" class="text-link refresh-options" :disabled="loading || !agent.credential_ready"
        @click="load()">{{ t('Refresh options', '刷新配置') }}</button>
    </template>
  </details>
</template>

<style scoped>
.agent-options { min-width: 0; padding: 8px 10px; font-size: var(--type-sm); }
.agent-options > :not(summary) { margin-block-start: 8px; }
.agent-option-status, .option-error p { margin: 0; overflow-wrap: anywhere; font-size: var(--type-sm); }
.agent-option-status, .model-options summary span, .effort-options legend { color: var(--muted); }
.option-error { color: var(--danger-ink); }
.option-error button + button { margin-inline-start: 8px; }
.model-options { padding: 6px 8px; min-width: 0; }
.model-options summary { overflow-wrap: anywhere; }
.model-options summary strong { margin-inline-start: 8px; }
.model-choices { display: grid; gap: 2px; margin-top: 6px; max-height: 13rem; overflow: auto; }
.model-choices button { justify-content: flex-start; text-align: start; }
.model-choices button, .effort-options button { overflow-wrap: anywhere; }
.agent-options button[aria-pressed="true"] { background: var(--accent-wash); color: var(--accent-ink); }
.effort-options { border: 0; padding: 0; margin: 0; min-width: 0; }
.effort-options > div { display: flex; flex-wrap: wrap; gap: 4px; padding-top: 4px; }
.refresh-options { display: block; }
</style>
