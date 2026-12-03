<script setup lang="ts">
import { t } from '../preferences'
import { reviewStates, taskStates, type DispatchContext } from './api'

defineProps<{ context: DispatchContext }>()
</script>

<template>
  <div class="dispatch-context">
    <details class="disclosure-surface">
      <summary>{{ t('Global information', '全局信息') }}</summary>
      <dl>
        <dt>{{ t('Round objective', '本轮目标') }}</dt><dd>{{ context.global_info.objective }}</dd>
        <template v-if="context.global_info.acceptance">
          <dt>{{ t('Acceptance', '验收标准') }}</dt><dd>{{ context.global_info.acceptance }}</dd>
        </template>
        <dt>{{ t('Constraints', '约束') }}</dt><dd>{{ context.global_info.constraints }}</dd>
        <dt>{{ t('Plan revision', '计划版本') }}</dt><dd>{{ context.global_info.revision }}</dd>
        <template v-if="context.global_info.captured_at">
          <dt>{{ t('Dispatched at', '派发时间') }}</dt><dd>{{ new Date(context.global_info.captured_at).toLocaleString() }}</dd>
        </template>
      </dl>
      <ul>
        <li v-for="item in context.global_info.tasks" :key="item.key">
          {{ item.title }} · {{ item.agent }} · {{ t(...taskStates[item.status]) }}
        </li>
      </ul>
    </details>
    <details class="disclosure-surface">
      <summary>{{ t('Subtask information', '子任务信息') }}</summary>
      <p>{{ context.subtask_info.objective }}</p>
      <p v-if="context.subtask_info.workspace?.name">
        {{ t('Workspace', '工作区') }} · {{ context.subtask_info.workspace.name }}
      </p>
      <p>{{ t('Deliverable', '交付物') }} · {{ context.subtask_info.deliverable === 'files'
        ? t('File proposal', '文件变更提案') : t('Text', '文本') }}</p>
      <ul v-if="context.subtask_info.upstream.length">
        <li v-for="item in context.subtask_info.upstream" :key="item.key">
          <strong>{{ item.key }}</strong> · {{ t(...reviewStates[item.review]) }} · <code>{{ item.version.slice(0, 8) }}</code>
          <p v-if="item.summary">{{ item.summary }}</p>
          <small v-if="item.files.length">{{ item.files.map(file => file.path).join(' · ') }}</small>
        </li>
      </ul>
      <p v-else class="muted">{{ t('No prerequisites', '无上游依赖') }}</p>
      <p v-if="context.subtask_info.output_contract" class="muted">{{ context.subtask_info.output_contract }}</p>
      <details v-for="input in context.subtask_info.workspace?.inputs" :key="input.path" class="workspace-input">
        <summary>{{ input.path }}</summary>
        <pre>{{ input.content }}</pre>
      </details>
    </details>
  </div>
</template>

<style scoped>
.dispatch-context { display: grid; gap: 7px; min-width: 0; }
.dispatch-context > details { padding: 8px 10px; }
.dispatch-context dl { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 6px 10px; }
.dispatch-context dt, .dispatch-context small { color: var(--muted); }
.dispatch-context dd { margin: 0; }
.dispatch-context :is(dd, li, p, summary) { white-space: pre-wrap; overflow-wrap: anywhere; }
.dispatch-context p { margin: 6px 0; }
.dispatch-context ul { padding-inline-start: 20px; margin: 8px 0 0; }
.workspace-input pre { max-height: 220px; padding: 8px; overflow: auto; }
</style>
