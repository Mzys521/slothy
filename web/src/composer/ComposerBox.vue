<script setup lang="ts">
import { ref, type TextareaHTMLAttributes } from 'vue'
import { Send } from 'lucide-vue-next'
import ModelPicker from '../ModelPicker.vue'
import type { ModelItem } from '../workApi'

defineProps<{
  label: string
  placeholder: string
  inputAttrs?: TextareaHTMLAttributes
  submitLabel: string
  submitDisabled?: boolean
  models: ModelItem[]
  selectedModel?: ModelItem
  reasoningEffort?: string
  modelDisabled?: boolean
}>()
const draft = defineModel<string>({ required: true })
const modelId = defineModel<string>('modelId', { required: true })
const emit = defineEmits<{ submit: []; effort: [string] }>()
const input = ref<HTMLTextAreaElement>()
const picker = ref<InstanceType<typeof ModelPicker>>()
defineExpose({ input, openModels: () => picker.value?.openModels() })
</script>

<template>
  <form class="composer" @submit.prevent="emit('submit')">
    <slot name="before-input" />
    <textarea ref="input" v-model="draft" rows="1" :aria-label="label" :placeholder="placeholder" v-bind="inputAttrs"></textarea>
    <slot name="after-input" />
    <div class="composer-actions">
      <slot />
      <ModelPicker ref="picker" v-model="modelId" :items="models" :selected="selectedModel"
        :effort="reasoningEffort" :disabled="modelDisabled" @effort="emit('effort', $event)" />
      <slot name="submit">
        <button class="voice-button" type="submit" :disabled="submitDisabled" :aria-label="submitLabel"><Send aria-hidden="true" /></button>
      </slot>
    </div>
  </form>
</template>
