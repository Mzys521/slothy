<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import { t } from './preferences'
import type { ModelItem } from './workApi'

const props = defineProps<{ items: ModelItem[]; labelledBy: string }>()
const model = defineModel<string | null>({ required: true })
const root = ref<HTMLElement>()
const input = ref<HTMLInputElement>()
const list = ref<HTMLElement>()
const listId = useId() + '-models'
const opensAbove = ref(false)
const listSpace = ref<number>()
let scrollArea: HTMLElement | null = null
const open = ref(false)
const query = ref('')
const activeIndex = ref(-1)
const matches = computed(() => {
  const term = query.value.trim().toLowerCase()
  return props.items.filter(item => item.id.toLowerCase().includes(term) || item.display_name?.toLowerCase().includes(term))
})
const visible = computed(() => open.value && matches.value.length > 0)
const optionId = (index: number) => listId + '-' + index
const activeId = computed(() => visible.value && matches.value[activeIndex.value] ? optionId(activeIndex.value) : undefined)

function fitSuggestions() {
  if (!root.value || !list.value) return
  const anchor = root.value.getBoundingClientRect()
  const region = scrollArea?.getBoundingClientRect()
  const top = Math.max(0, region?.top ?? 0)
  const bottom = Math.min(innerHeight, region?.bottom ?? innerHeight)
  if (anchor.bottom <= top || anchor.top >= bottom) {
    close()
    return
  }
  const below = bottom - anchor.bottom - 12
  const above = anchor.top - top - 12
  opensAbove.value = below < Math.min(list.value.scrollHeight, innerHeight * .4) && above > below
  listSpace.value = Math.max(0, Math.floor(opensAbove.value ? above : below))
}

watch([visible, matches], fitSuggestions, { flush: 'post' })
onMounted(() => {
  scrollArea = root.value?.closest<HTMLElement>('.settings-page') ?? null
  scrollArea?.addEventListener('scroll', fitSuggestions, { passive: true })
  window.addEventListener('resize', fitSuggestions)
})
onBeforeUnmount(() => {
  scrollArea?.removeEventListener('scroll', fitSuggestions)
  window.removeEventListener('resize', fitSuggestions)
})

function openAll() {
  query.value = ''
  activeIndex.value = -1
  open.value = true
}

function close() {
  activeIndex.value = -1
  open.value = false
}

function toggle() {
  if (visible.value) close()
  else {
    input.value?.focus()
    openAll()
  }
}

function updateSuggestions(event: Event) {
  if ((event as InputEvent).isComposing) return
  query.value = (event.target as HTMLInputElement).value
  activeIndex.value = -1
  open.value = true
}

function choose(id: string) {
  model.value = id
  close()
}

function onFocusOut(event: FocusEvent) {
  if (!(event.relatedTarget instanceof Node) || !root.value?.contains(event.relatedTarget)) close()
}

function onKeydown(event: KeyboardEvent) {
  if (event.isComposing) return
  if (event.key === 'Escape' && visible.value) {
    event.preventDefault()
    close()
    return
  }
  if (event.key === 'Enter' && activeId.value) {
    const selected = matches.value[activeIndex.value]
    if (selected) {
      event.preventDefault()
      choose(selected.id)
    }
    return
  }
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
  if (!open.value) openAll()
  const count = matches.value.length
  if (!count) return
  event.preventDefault()
  const down = event.key === 'ArrowDown'
  const current = activeIndex.value
  const next = current < 0 ? (down ? 0 : count - 1) : (current + (down ? 1 : -1) + count) % count
  activeIndex.value = next
  void nextTick(() => list.value?.children.item(next)?.scrollIntoView({ block: 'nearest' }))
}
</script>

<template>
  <div ref="root" class="memory-model-input" @focusout="onFocusOut">
    <input ref="input" v-model="model" type="text" role="combobox" maxlength="256" autocomplete="off"
      :placeholder="t('Follow main model', '跟随主模型')" :aria-labelledby="labelledBy" aria-autocomplete="list"
      :aria-expanded="visible" :aria-controls="visible ? listId : undefined" :aria-activedescendant="activeId"
      @focus="openAll" @click="!open && openAll()" @input="updateSuggestions" @keydown="onKeydown">
    <button v-if="items.length" type="button" tabindex="-1" :aria-expanded="visible" :aria-controls="visible ? listId : undefined"
      :aria-label="t('Toggle model suggestions', '展开或收起模型候选')" @pointerdown.prevent @click="toggle">
      <ChevronDown aria-hidden="true" />
    </button>
    <ul v-if="visible" :id="listId" ref="list" class="memory-model-options disclosure-surface"
      :class="{ 'opens-above': opensAbove }" :style="{ '--options-space': listSpace === undefined ? undefined : listSpace + 'px' }"
      role="listbox" :aria-labelledby="labelledBy">
      <li v-for="(item, index) in matches" :id="optionId(index)" :key="item.id" role="option" :aria-selected="activeIndex === index"
        @pointerdown.prevent @pointermove="activeIndex = index" @click="choose(item.id)">
        <strong>{{ item.id }}</strong><small v-if="item.display_name && item.display_name !== item.id">{{ item.display_name }}</small>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.memory-model-input { position: relative; min-inline-size: 0; }
input { width: 100%; min-height: 42px; padding: 10px 42px 10px 12px; border: 0; border-radius: var(--radius); background: var(--neutral); color: var(--ink); }
input::placeholder { color: var(--muted); opacity: 1; }
button { position: absolute; inset-block: 4px; inset-inline-end: 4px; display: grid; place-items: center; width: 34px; border-radius: var(--radius); color: var(--muted); }
button:hover, button[aria-expanded="true"] { background: var(--accent-wash); color: var(--accent-ink); }
svg { width: 15px; height: 15px; }
button[aria-expanded="true"] svg { transform: rotate(180deg); }
.memory-model-options { position: absolute; z-index: 3; inset-block-start: calc(100% + 6px); inset-inline: 0; max-block-size: min(16rem, 40dvh, var(--options-space, 40dvh)); overflow: auto; overscroll-behavior: contain; margin: 0; padding: 5px; list-style: none; }
.memory-model-options.opens-above { inset-block: auto calc(100% + 6px); }
li { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 2px 10px; padding: 7px 9px; border-radius: var(--radius); cursor: pointer; overflow-wrap: anywhere; }
li[aria-selected="true"] { background: var(--accent-wash); color: var(--accent-ink); }
li small { color: var(--muted); }
</style>
