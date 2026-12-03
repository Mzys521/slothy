<script setup lang="ts">
import { computed } from 'vue'
import { t } from '../preferences'
import type { Agent, DraftUpdate, Run, TaskDraft } from './api'

const props = defineProps<{
  draft: DraftUpdate & { tasks: TaskDraft[] }
  run: Run
  task?: TaskDraft
  agents: Agent[]
  disabled: boolean
}>()
const emit = defineEmits<{ dependency: [from: string, to: string, enabled: boolean]; remove: [key: string] }>()
const available = computed(() => props.agents.filter(agent => agent.credential_ready))
const assigned = computed(() => available.value.filter(agent => props.draft.agent_ids.includes(agent.id)))

function setParticipant(id: string, checked: boolean) {
  props.draft.agent_ids = checked ? [...props.draft.agent_ids, id] : props.draft.agent_ids.filter(value => value !== id)
}

function setReference(task: TaskDraft, path: string, checked: boolean) {
  const paths = task.reference_files ?? props.run.reference_files
  task.reference_files = checked ? [...paths, path] : paths.filter(value => value !== path)
}
</script>

<template>
  <div class="plan-inspector">
    <fieldset v-if="task" class="plan-fields" :disabled="disabled">
      <label>
        {{ t('Title', '任务标题') }}
        <input v-model="task.title" maxlength="120" required>
      </label>
      <label>
        {{ t('Instructions', '任务指令') }}
        <textarea v-model="task.instruction" maxlength="3500" rows="4" required></textarea>
      </label>
      <label>
        {{ t('Assigned agent', '执行 Agent') }}
        <select v-model="task.agent_id" required>
          <option v-if="!assigned.some(agent => agent.id === task?.agent_id)" :value="task.agent_id" disabled>
            {{ t('Select an available agent', '请选择可用 Agent') }}
          </option>
          <option v-for="agent in assigned" :key="agent.id" :value="agent.id">{{ agent.name }}</option>
        </select>
      </label>
      <label v-if="run.file_changes">
        {{ t('Deliverable', '交付物') }}
        <select v-model="task.deliverable">
          <option value="text">{{ t('Text', '文本') }}</option>
          <option value="files">{{ t('File proposal', '文件变更提案') }}</option>
        </select>
      </label>
      <fieldset v-if="draft.tasks.length > 1" class="option-group">
        <legend>{{ t('Dependencies', '上游依赖') }}</legend>
        <template v-for="parent in draft.tasks" :key="parent.key">
          <label v-if="parent.key !== task.key" class="check-field">
            <input type="checkbox" :checked="task.depends_on.includes(parent.key)"
              @click.prevent="emit('dependency', parent.key, task.key, !task.depends_on.includes(parent.key))">
            {{ parent.title || t('Untitled task', '未命名任务') }}
          </label>
        </template>
      </fieldset>
      <fieldset v-if="run.reference_files.length" class="option-group">
        <legend>{{ t('Reference files', '参考文件') }}</legend>
        <label v-for="path in run.reference_files" :key="path" class="check-field">
          <input type="checkbox" :checked="(task.reference_files ?? run.reference_files).includes(path)"
            @change="setReference(task, path, ($event.target as HTMLInputElement).checked)">
          <span>{{ path }}</span>
        </label>
      </fieldset>
      <button type="button" class="text-link remove-task" :disabled="draft.tasks.length <= 1"
        @click="emit('remove', task.key)">{{ t('Delete task', '删除任务') }}</button>
    </fieldset>

    <fieldset v-else class="plan-fields" :disabled="disabled">
      <label>
        {{ t('Objective', '本轮目标') }}
        <textarea v-model="draft.objective" maxlength="6000" rows="4" required></textarea>
      </label>
      <label>
        {{ t('Acceptance criteria', '验收标准') }}
        <textarea v-model="draft.acceptance" maxlength="2500" rows="3"></textarea>
      </label>
      <fieldset class="option-group">
        <legend>{{ t('Participants', '参与 Agent') }}</legend>
        <label v-for="agent in available" :key="agent.id" class="check-field">
          <input type="checkbox" :checked="draft.agent_ids.includes(agent.id)"
            :disabled="draft.agent_ids.length >= 6 && !draft.agent_ids.includes(agent.id)"
            @change="setParticipant(agent.id, ($event.target as HTMLInputElement).checked)">
          {{ agent.name }}
        </label>
      </fieldset>
    </fieldset>
  </div>
</template>

<style scoped>
.plan-fields, .option-group { display: grid; gap: 12px; min-width: 0; margin: 0; padding: 0; border: 0; }
.plan-fields > label { display: grid; gap: 5px; color: var(--muted); }
.plan-fields :is(input:not([type="checkbox"]), textarea, select) {
  width: 100%;
  min-width: 0;
  padding: 7px 8px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--canvas);
  color: var(--ink);
}
.plan-fields textarea { resize: vertical; }
.option-group { gap: 5px; border-block-start: 1px solid var(--line); padding-block-start: 6px; }
.option-group legend { padding-inline-end: 6px; color: var(--muted); }
.check-field { display: flex; align-items: baseline; gap: 7px; overflow-wrap: anywhere; }
.check-field input { accent-color: var(--accent-ink); flex: none; }
.remove-task { justify-self: start; color: var(--danger-ink); }
</style>
