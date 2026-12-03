import { computed, ref, watch } from 'vue'
import { readLocal, writeLocal } from '../preferences'
import { workRequest, type ModelItem } from '../workApi'

/** Keep the model catalog and the saved composer preferences in sync. */
export function useModelSelection() {
  const model = ref(readLocal('adaptive.model', 'auto'))
  const models = ref<ModelItem[]>([])
  const defaultModel = ref<string | null>(null)
  const reasoningLevels = ref(readLocal<Record<string, string>>('adaptive.reasoningLevels', {}))
  const selectedModel = computed(() => models.value.find(item =>
    item.id === (model.value === 'auto' ? defaultModel.value : model.value),
  ))
  const reasoningEffort = computed(() => {
    const selected = selectedModel.value
    if (!selected) return undefined
    const saved = reasoningLevels.value[selected.id]
    return saved && selected.reasoning_levels.includes(saved) ? saved : selected.default_effort ?? undefined
  })

  watch(model, value => writeLocal('adaptive.model', value))

  function setReasoningEffort(value: string) {
    const selected = selectedModel.value
    if (!selected?.reasoning_levels.includes(value)) return
    reasoningLevels.value[selected.id] = value
    writeLocal('adaptive.reasoningLevels', reasoningLevels.value)
  }

  async function loadModels() {
    const result = await workRequest<{ items: ModelItem[]; default: string | null }>('/models')
    models.value = result.items
    defaultModel.value = result.default
    if (model.value !== 'auto' && !models.value.some(item => item.id === model.value)) {
      model.value = 'auto'
    }
  }

  return { model, models, selectedModel, reasoningEffort, setReasoningEffort, loadModels }
}
