<script setup lang="ts">
import { ref } from 'vue'
import MonitorCard from '../monitor/MonitorCard.vue'
import { t } from '../preferences'
import type { PlanMode, Run } from './api'

defineProps<{ disabled: boolean; tooManyReferences: boolean; round?: Run }>()
const mode = defineModel<PlanMode>('mode', { required: true })
const acceptance = defineModel<string>('acceptance', { required: true })
const fileChanges = defineModel<boolean>('fileChanges', { required: true })
const references = defineModel<string>('references', { required: true })
const referenceField = ref<HTMLTextAreaElement>()

defineExpose({ focusReferences: () => referenceField.value?.focus() })
</script>

<template>
  <MonitorCard class="task-options">
    <h3>{{ t('Task options', '任务选项') }}</h3>
    <fieldset :disabled="disabled">
      <legend>{{ t('Dispatch mode', '派发方式') }}</legend>
      <div class="dispatch-modes">
        <button type="button" class="quiet-button" :aria-pressed="(round?.mode ?? mode) === 'review'" @click="mode = 'review'">
          {{ t('Review full plan', '确认完整分工') }}
        </button>
        <button type="button" class="quiet-button" :aria-pressed="(round?.mode ?? mode) === 'quick'" @click="mode = 'quick'">
          {{ t('Dispatch by objective', '按目标派发') }}
        </button>
      </div>
    </fieldset>
    <label>
      {{ t('Acceptance criteria', '验收标准') }}
      <textarea :value="round?.acceptance ?? acceptance" :disabled="disabled" maxlength="2500" rows="2"
        @input="acceptance = ($event.target as HTMLTextAreaElement).value"></textarea>
    </label>
    <label class="file-option">
      <input :checked="round?.file_changes ?? fileChanges" type="checkbox" :disabled="disabled"
        @change="fileChanges = ($event.target as HTMLInputElement).checked">
      {{ t('Allow staged file proposals', '允许暂存文件变更提案') }}
    </label>
    <label>
      {{ t('Reference files to share', '允许共享的参考文件') }}
      <textarea ref="referenceField" :value="round?.reference_files.join('\n') ?? references" :disabled="disabled" rows="2" maxlength="3200"
        @input="references = ($event.target as HTMLTextAreaElement).value"
        :placeholder="t('One workspace-relative UTF-8 path per line', '每行一个工作区相对路径，支持 UTF-8 文本')"></textarea>
      <small>{{ t('Local Agents get a working copy of the files approved for their task.',
        '本机 Agent 会在执行目录中读取本轮获准的文件副本。') }}</small>
    </label>
    <p v-if="tooManyReferences" role="alert">{{ t('Choose up to 12 reference files.', '最多选择 12 个参考文件。') }}</p>
  </MonitorCard>
</template>

<style scoped>
.task-options { display: grid; gap: 10px; min-width: 0; }
.task-options h3 { margin: 0; font-size: var(--type-body); }
.task-options fieldset { margin: 0; padding: 0; min-width: 0; border: 0; }
.task-options legend, .task-options label { font-size: var(--type-sm); color: var(--muted); }
.dispatch-modes { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
.dispatch-modes [aria-pressed="true"] { background: var(--accent-wash); color: var(--accent-ink); }
.task-options label { display: grid; gap: 5px; }
.task-options .file-option { display: flex; align-items: center; gap: 8px; }
.file-option input { margin: 0; accent-color: var(--accent-ink); }
.task-options textarea {
  min-width: 0; padding: 7px 9px; border: 1px solid var(--line); border-radius: var(--radius);
  background: var(--surface); color: var(--ink); resize: vertical;
}
.task-options p { margin: 0; color: var(--danger-ink); font-size: var(--type-sm); }
</style>
