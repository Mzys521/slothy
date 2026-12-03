<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch, type TextareaHTMLAttributes } from 'vue'
import { ChevronDown, ChevronRight, CircleAlert, File as FileIcon, History, Image as ImageIcon, LoaderCircle, PanelRight, Plus, ShieldCheck, Square, SquarePlus, Trash2, X } from 'lucide-vue-next'
import { activeSession, activeWorkspace, cleanupConflict, cleanupConflictMessage, clearSession, fileRequestId, newChat, retryPlan, runningRequests as requestControllers, runningSessions, runningTurnIds, selectSession, sessions, sessionWorkspace, syncThreadMessages, workspaces, type ChatMode, type RetryPlan, type Session, type Turn, type WorkOptions } from './chat'
import { readLocal, settings, t, writeLocal } from './preferences'
import MarkdownText from './MarkdownText.vue'
import ReasoningTrace from './ReasoningTrace.vue'
import CopyMessage from './CopyMessage.vue'
import SessionHistory from './SessionHistory.vue'
import AgentContextPanel from './AgentContextPanel.vue'
import { ApiError, memoryScope, streamWorkRequest, threadPath, uploadAttachment, workRequest, type ImageInputWarning, type MemoryReceipt, type ToolReview, type WorkReply, type ToolArtifact } from './workApi'
import RunActivityTrace from './RunActivityTrace.vue'
import ChangedFiles from './ChangedFiles.vue'
import ConversationRail from './ConversationRail.vue'
import ConversationStats from './ConversationStats.vue'
import UserAvatar from './UserAvatar.vue'
import { brandAsset } from './brand'
import { callRisk, downloadArtifact, irreversibleCall, riskLabel } from './toolResults'
import ComposerBox from './composer/ComposerBox.vue'
import ComposerPalette from './composer/ComposerPalette.vue'
import ConversationModes from './composer/ConversationModes.vue'
import ConversationWelcome from './composer/ConversationWelcome.vue'
import ReferenceChip from './composer/ReferenceChip.vue'
import { useComposerPalette } from './composer/useComposerPalette'
import { useComposerCommands } from './composer/useComposerCommands'
import { useModelSelection } from './composer/useModelSelection'
import type { PaletteItem } from './composer/types'
import { beginSessionRequest, finishSessionRequest, liveReplies, liveReasoning, pendingSessionActions, sessionVersion } from './sessionRuns'
import { ReadGuard } from './readGuard'
import { commandAvailable, filterCommands, findCommand, parseCommand } from './commands/registry'
import type { CommandName } from './commands/types'
import { searchReferences } from './references/providers'
import { referenceKey, referencePayload, type ReferenceItem, type ReferenceKind } from './references/types'
import { replaceToken, unresolvedMentions, type ComposerTrigger } from './references/parser'

const IMAGE_EXTENSIONS = new Set(['.png', '.jpg', '.jpeg', '.webp', '.gif'])
const CLIPBOARD_IMAGE_EXTENSIONS: Record<string, string> = {
  'image/png': '.png', 'image/jpeg': '.jpg', 'image/webp': '.webp', 'image/gif': '.gif',
}
const IMAGE_FILE_LIMIT = 5 * 1024 * 1024
const IMAGE_MESSAGE_LIMIT = 20 * 1024 * 1024

function uploadExtension(filename: string) {
  const dot = filename.lastIndexOf('.')
  return dot < 0 ? '' : filename.slice(dot).toLowerCase()
}

function isImageAttachment(filename: string) {
  return IMAGE_EXTENSIONS.has(uploadExtension(filename))
}

function imageNotice(warning: ImageInputWarning) {
  if (warning === 'unsupported') return t(
    'The selected model cannot understand images. This reply uses the text and any readable documents.',
    '当前模型无法理解图片。本次回复仅使用文字及可读文档。',
  )
  if (warning === 'too_large') return t(
    'The images exceed 20 MiB in total. This reply uses the text and any readable documents.',
    '本轮图片合计超过 20 MiB。本次回复仅使用文字及可读文档。',
  )
  return t(
    'Image support could not be verified. This reply uses the text and any readable documents.',
    '未能确认当前模型可以理解图片。本次回复仅使用文字及可读文档。',
  )
}

const emit = defineEmits<{ memory: [id: string]; graph: [id: string]; evidence: [thread: string, run: string]; memoryReview: []; closeContext: []; tother: [] }>()
const props = defineProps<{ memoryId?: string }>()
const session = computed(() => sessions.value.find(item => item.id === activeSession.value))
const mode = ref<ChatMode>(session.value?.mode ?? readLocal('adaptive.chatMode', 'chat'))
const archived = computed(() => Boolean(session.value?.archived))
const draft = ref('')
const files = ref<File[]>([])
const imagePreviews = ref(new Map<File, string>())
watch(() => files.value.filter(file => isImageAttachment(file.name)), images => {
  const previews = new Map<File, string>()
  for (const file of images) previews.set(file, imagePreviews.value.get(file) ?? URL.createObjectURL(file))
  for (const [file, url] of imagePreviews.value) if (!previews.has(file)) URL.revokeObjectURL(url)
  imagePreviews.value = previews
})
const historyOpen = ref(false)
const historyArea = ref<HTMLElement>()
const historyTrigger = ref<HTMLButtonElement>()
let disposed = false
const confirmClear = ref(false)
const activityOpen = ref(new Set<string>())
const work = ref<WorkOptions>({ approval: readLocal<WorkOptions>('adaptive.workOptions', { approval: 'ask' }).approval })
const { model, models, selectedModel, reasoningEffort, setReasoningEffort, loadModels } = useModelSelection()
const transcript = ref<HTMLElement>()
const composerBox = ref<InstanceType<typeof ComposerBox>>()
const composer = computed(() => composerBox.value?.input)
const fileInput = ref<HTMLInputElement>()
const workBusy = computed(() => runningSessions.has(activeSession.value) || pendingSessionActions.has(activeSession.value))
const workError = ref('')
// Files that still belong to one local turn, so a retry can finish interrupted uploads.
// 仍属于某个本地轮次的文件，使重试可以完成中断的上传。
const pendingUploads = new Map<string, File[]>()
// Only the latest approval read of a session may publish its result.
// 只有某个会话最新的审批读取可以提交结果。
const reviewReads = new ReadGuard<string>()
const selectedReferences = ref<ReferenceItem[]>([])
const referenceTextConfirm = ref(false)
const composerArea = ref<HTMLElement>()
const confirmationArea = ref<HTMLElement>()
const command = useComposerCommands({ session, mode, model, models, draft, busy: workBusy,
  create: createSession, switchMode, clear: resetDraft, attach: () => fileInput.value?.click(),
  openModel: () => composerBox.value?.openModels(), arguments: askCommandArguments,
  stop: stopCurrent, retry: retryCurrent, error: showWorkError })
const palette = useComposerPalette(draft, composer, paletteItems, commitPalette)
const composerInputAttrs = computed<TextareaHTMLAttributes>(() => ({
  role: 'combobox',
  'aria-autocomplete': 'list',
  'aria-haspopup': 'listbox',
  'aria-expanded': Boolean(palette.trigger.value),
  'aria-controls': palette.trigger.value ? 'composer-palette-list' : undefined,
  'aria-activedescendant': palette.trigger.value && palette.items.value.length && !palette.loading.value
    ? 'composer-option-' + palette.selected.value : undefined,
  onInput: palette.update,
  onClick: palette.update,
  onBlur: () => palette.close(),
  onKeyup: event => {
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') palette.update()
  },
  onCompositionstart: palette.compositionStart,
  onCompositionend: palette.compositionEnd,
  onKeydown: onComposerKey,
  onPaste: onPasteImages,
}))
const paletteTitle = computed(() => palette.trigger.value?.kind === 'add' ? t('Add and commands', '添加与命令')
  : palette.trigger.value?.kind === 'reference' ? t('References', '引用')
    : palette.trigger.value?.kind === 'argument' ? '/' + palette.trigger.value.command : t('Commands', '命令'))
watch(command.confirmation, value => { if (value) void nextTick(() => confirmationArea.value?.querySelector<HTMLButtonElement>('button')?.focus()) })
const pendingReview = computed(() => session.value?.pendingReview)
const irreversibleReview = computed(() => pendingReview.value?.calls.some(irreversibleCall) ?? false)
const reviewPanel = ref<HTMLElement>()
// A high-risk review is non-modal; start keyboard focus on Reject, never on approval.
// 高危审查沿用非模态面板，键盘焦点从拒绝开始，不默认选中批准。
watch(() => pendingReview.value?.approval_id, id => {
  if (id && irreversibleReview.value) void nextTick(() => reviewPanel.value?.querySelector<HTMLButtonElement>('button')?.focus())
}, { immediate: true })
const panelOpen = ref(Boolean(props.memoryId))
watch(() => props.memoryId, id => { panelOpen.value = Boolean(id) })
/** Close the context panel and notify the parent when it was opened from memory detail. / 关闭上下文面板，并在从记忆详情打开时通知父组件。 */
function closePanel() {
  panelOpen.value = false
  if (props.memoryId) emit('closeContext')
}
watch(work, value => writeLocal('adaptive.workOptions', value), { deep: true })
watch(mode, value => writeLocal('adaptive.chatMode', value))
// Switching sessions resets the local draft and mirrors the session mode.
// 切换会话时重置本地草稿，并同步该会话的模式。
watch(activeSession, () => {
  if (session.value) mode.value = session.value.mode ?? 'chat'
  panelOpen.value = Boolean(props.memoryId)
  resetDraft()
}, { flush: 'sync' })
watch(() => session.value?.mode, value => {
  if (session.value?.draft && value) mode.value = value
})
onMounted(async () => {
  document.addEventListener('pointerdown', closeMenus)
  try {
    await loadModels()
  } catch (error) {
    showWorkError(error)
  }
})
onUnmounted(() => {
  document.removeEventListener('pointerdown', closeMenus)
  for (const url of imagePreviews.value.values()) URL.revokeObjectURL(url)
  disposed = true
  resetDraft()
})
const turns = computed(() => session.value?.turns ?? [])
watch([
  () => { const id = runningTurnIds[activeSession.value]; return id ? liveReplies.value[id] : undefined },
  () => { const id = runningTurnIds[activeSession.value]; return id ? liveReasoning.value[id] : undefined },
], () => {
  const area = transcript.value
  if (area && area.scrollHeight - area.scrollTop - area.clientHeight < 100) scrollToEnd()
})
const empty = computed(() => !turns.value.length)
const canSend = computed(() => Boolean(draft.value.trim() || files.value.length || selectedReferences.value.length))
// Reload pending review and transcript whenever the selected session changes.
// 选中会话变化时重新加载待审批状态与消息记录。
watch(() => session.value, async target => {
  if (!target?.apiThreadId || runningSessions.has(target.id)) return
  await refreshReview(target)
  try {
    await syncThreadMessages(target)
    if (target.id === activeSession.value) scrollToEnd()
  } catch (error) {
    if (target.id === activeSession.value) showWorkError(error)
  }
}, { immediate: true })

/**
 * Toggle a string id inside one of the collapsible state sets.
 * 在可折叠状态集合中切换某个 id。
 *
 * @param items - Set to mutate. / 待修改的集合。
 * @param id - Id to add or remove. / 要添加或移除的 id。
 */
function toggle(items: Set<string>, id: string) {
  if (items.has(id)) items.delete(id)
  else items.add(id)
}
/** Pin the transcript to its latest message on the next tick. / 在下一个 tick 将对话记录滚动到底部。 */
function scrollToEnd() {
  void nextTick(() => {
    if (transcript.value) transcript.value.scrollTop = transcript.value.scrollHeight
  })
}
/** Append the draft as a new turn and hand it to the agent. / 将草稿作为新一轮追加并交给 Agent 处理。 */
function submit(allowUnresolved?: unknown) {
  const parsed = parseCommand(draft.value)
  if (parsed) {
    const input = draft.value
    palette.close()
    void command.run(parsed.name, parsed.argument).then(accepted => {
      if (accepted && draft.value === input) draft.value = ''
    }).catch(showWorkError)
    return
  }
  if (draft.value.trim() === '/') { palette.update(); return }
  if (command.busy.value) return
  if (allowUnresolved !== true && unresolvedMentions(draft.value).length) { referenceTextConfirm.value = true; return }
  if (archived.value || workBusy.value || runningSessions.has(activeSession.value) || pendingReview.value || !canSend.value) return
  if (session.value?.pendingRun) {
    showWorkError(new Error(t('Continue the saved run before sending a new message.', '请先从检查点继续当前任务，再发送新消息。')))
    return
  }
  const text = draft.value.trim()
  const uploads = [...files.value]
  const attachments = uploads.map(file => file.name)
  const turn: Turn = {
    id: crypto.randomUUID(), prompt: text, memory: settings.personalizedMemory,
    time: new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date()),
    files: attachments, model: model.value, reasoningEffort: reasoningEffort.value,
    references: [...selectedReferences.value],
    ...(mode.value === 'work'
      ? { work: { ...work.value } }
      : {}),
  }
  // The local turn id is also the request identity, so retries can never fork a second run.
  // 本地轮次 ID 同时是请求标识，使重试不会创建第二个运行。
  turn.clientRequestId = turn.id
  if (!session.value) newChat(mode.value)
  if (!session.value) return
  if (!session.value.title) session.value.title = (text || attachments[0] || '').slice(0, 52)
  session.value.draft = false
  session.value.turns.push(turn)
  draft.value = ''
  files.value = []
  selectedReferences.value = []
  palette.close()
  scrollToEnd()
  void sendToAgent(session.value, session.value.turns.at(-1)!, uploads)
}
/**
 * Surface a work request failure as the composer-level error message.
 * 将工作请求失败显示为输入区级别的错误信息。
 *
 * @param cause - Value thrown by the failed request. / 请求失败时抛出的值。
 */
function showWorkError(cause: unknown) {
  workError.value = cleanupConflict(cause) ? cleanupConflictMessage()
    : cause instanceof Error ? cause.message : t('Work request failed.', '工作请求失败。')
}
/**
 * Finds the turn that owns a run id, matching only stable identity.
 * 仅按稳定标识查找运行所属的轮次。
 *
 * @param target - Session to search. / 待搜索的会话。
 * @param runId - Run identity to match. / 待匹配的运行标识。
 * @returns The owning turn, if known. / 所属轮次；未知时返回 undefined。
 */
function turnForRun(target: Session, runId: string | undefined | null) {
  return runId ? target.turns.find(turn => turn.serverRunId === runId) : undefined
}
/**
 * Adds the turn an approval belongs to when only the review was restored.
 * 仅在只恢复出审批时补充其所属轮次。
 *
 * @param target - Session that owns the review. / 审批所属会话。
 * @param review - Pending tool review. / 待处理的工具审批。
 * @returns The new turn, or undefined when the review carries no prompt. / 新建轮次；审批不含原文时为 undefined。
 */
function reviewTurn(target: Session, review: ToolReview) {
  if (review.message === undefined) return undefined
  const turn: Turn = { id: review.run_id, serverRunId: review.run_id, prompt: review.message, time: '', files: [] }
  target.turns.push(turn)
  return turn
}
/**
 * Reload any pending tool review for a session and merge it into its turn.
 * 重新读取会话中待处理的工具审批，并合并到对应轮次。
 *
 * @param target - Session to refresh. / 需要刷新的会话。
 */
async function refreshReview(target: Session) {
  if (!target.apiThreadId) return
  const version = sessionVersion(target.id)
  const token = reviewReads.begin(target.id)
  try {
    const review = await workRequest<ToolReview | null>(threadPath(target.apiThreadId) + '/approval')
    // A newer read, a newer approval or a run started meanwhile owns this session state.
    // 较新的读取、较新的审批或期间启动的运行拥有该会话状态。
    if (!reviewReads.owns(token, target.id) || sessionVersion(target.id) !== version) return
    target.pendingReview = review
    if (!review) return
    const turn = turnForRun(target, review.run_id) ?? reviewTurn(target, review)
    if (!turn) return
    turn.activity = review.activity
    turn.metrics = review.metrics
    turn.memoryTrace = review.memory_trace
    turn.responseSource = review.response_source
    turn.usedMemoryIds = review.used_memory_ids
    turn.references = review.references ?? turn.references
    turn.usedReferenceIds = review.used_reference_ids ?? turn.usedReferenceIds
  } catch (cause) {
    if (reviewReads.owns(token, target.id) && sessionVersion(target.id) === version &&
      target.id === activeSession.value) showWorkError(cause)
  }
}
/**
 * Copy a completed or paused run's metadata into its turn and update pending state.
 * 将完成或暂停运行的元数据写入对应轮次，并更新待审批状态。
 *
 * @param target - Session that owns the turn. / 轮次所属会话。
 * @param turn - Turn receiving the reply metadata. / 接收回复元数据的轮次。
 * @param result - Completed reply or approval request returned by the server. / 服务端返回的完成回复或审批请求。
 */
function applyWorkReply(target: Session, turn: Turn, result: ToolReview | WorkReply) {
  turn.serverRunId = result.run_id
  turn.memoryTrace = result.memory_trace
  if (turn.files.some(isImageAttachment)) void loadModels().catch(() => {})
  turn.responseSource = result.response_source
  turn.usedMemoryIds = result.used_memory_ids
  if (result.activity) turn.activity = result.activity
  turn.metrics = result.metrics
  if ('references' in result && result.references) turn.references = result.references
  if ('used_reference_ids' in result) turn.usedReferenceIds = result.used_reference_ids
  if ('approval_id' in result) {
    target.pendingReview = result
  } else {
    target.pendingReview = null
    target.pendingRun = null
    turn.checkpointId = undefined
    turn.serverReply = result.response
    turn.reasoning = result.reasoning ?? liveReasoning.value[turn.id] ?? turn.reasoning
    delete liveReasoning.value[turn.id]
    turn.profileVersion = result.profile_version
    if (turn.memory && target.apiThreadId) void loadMemoryReceipts(target.apiThreadId, turn, result.run_id)
  }
  if (!disposed && target.id === activeSession.value) scrollToEnd()
}
/**
 * Stream one agent request and fold activity and delta events into the turn.
 * 流式执行一次 Agent 请求，并将活动与增量事件写入该轮次。
 *
 * @param path - API path to stream from. / 流式请求的接口路径。
 * @param body - JSON body sent to the endpoint. / 发送给接口的 JSON 请求体。
 * @param turn - Turn whose live state is updated while streaming. / 流式过程中持续更新的轮次。
 * @returns The final work reply or approval request. / 最终的回复或审批请求。
 */
function runStream(owner: string, path: string, body: object, turn: Turn, signal?: AbortSignal) {
  let toolCount = turn.activity?.filter(entry => entry.kind === 'tool').length ?? 0
  return streamWorkRequest(path, body, update => {
    if (update.event === 'activity') {
      turn.serverRunId = update.run_id
      const count = update.items.filter(entry => entry.kind === 'tool').length
      if (count > toolCount) delete liveReplies.value[turn.id]
      toolCount = count
      turn.activity = update.items
      turn.metrics = update.metrics
    } else if (update.event === 'reasoning') {
      liveReasoning.value[turn.id] = (liveReasoning.value[turn.id] ?? '') + update.text
    } else {
      liveReplies.value[turn.id] = (liveReplies.value[turn.id] ?? '') + update.text
    }
    const area = transcript.value
    if (!disposed && owner === activeSession.value && area && area.scrollHeight - area.scrollTop - area.clientHeight < 100) scrollToEnd()
  }, signal)
}
/**
 * Poll memory receipts until the background learning pass settles.
 * 轮询记忆回执，直到后台学习任务完成。
 *
 * @param thread - API thread id that produced the turn. / 产生该轮次的接口会话 id。
 * @param turn - Turn receiving saved memories and suggestions. / 接收已保存记忆与建议的轮次。
 * @param run - Run id whose receipts are requested. / 请求回执的运行 id。
 */
async function loadMemoryReceipts(thread: string, turn: Turn, run: string) {
  const path = threadPath(thread) + '/memory-receipts?run_id=' + encodeURIComponent(run)
  try {
    for (let attempt = 0; attempt < 12; attempt++) {
      const result = await workRequest<{ pending: boolean; items: MemoryReceipt[]; suggestion_ids: string[] }>(path)
      if (result.items.length) turn.savedMemories = result.items
      if (result.suggestion_ids?.length) turn.memorySuggestionIds = result.suggestion_ids
      if (!result.pending) return
      await new Promise(resolve => window.setTimeout(resolve, 700))
    }
  } catch {
    turn.memoryReceiptError = t('Could not load memory receipts.', '无法读取记忆回执。')
  }
}
/**
 * Keeps a failed request truthful: only this turn's own pending run is resumable.
 * 保持失败请求的状态准确：只有该轮次自己的待处理运行可恢复。
 *
 * @param target - Session that owns the turn. / 轮次所属会话。
 * @param turn - Turn that just failed. / 刚失败的轮次。
 * @param cause - Value the failed send threw. / 发送失败时抛出的值。
 */
function markResendable(target: Session, turn: Turn, cause: unknown) {
  // The archive merge may have replaced the turn object with the live copy.
  // 归档合并可能已用当前副本替换该轮次对象。
  const live = turnForRun(target, turn.serverRunId) ?? turn
  if (live.serverRunId && target.pendingRun?.run_id === live.serverRunId) return
  // A failure before or outside a run leaves no checkpoint to continue.
  // 运行之前或之外发生的失败不会留下可继续的检查点。
  live.checkpointId = undefined
  // An unfinished cleanup is temporary; the conflict message already says to try again.
  // 未完成的清理属于临时状态，冲突提示已说明稍后重试。
  if (cleanupConflict(cause)) return
  const hint = t('Nothing was saved for this request: use /retry to send it again.',
    '该请求尚未创建运行：可使用 /retry 重新发送。')
  if (live.serverError && !live.serverError.includes(hint)) live.serverError = live.serverError + ' ' + hint
}
/**
 * Create the thread if needed, upload attachments, stream the run and record its outcome.
 * 按需创建会话、上传附件、流式执行并记录结果。
 *
 * @param target - Session the turn belongs to. / 该轮次所属会话。
 * @param turn - Turn to send and complete. / 要发送并补全的轮次。
 * @param uploads - Files to upload before sending. / 发送前要上传的文件。
 * @returns Whether a final reply completed the run. / 运行是否以最终回复完成。
 */
async function sendToAgent(target: Session, turn: Turn, uploads: File[]) {
  const agentMode = turn.work ? 'work' : 'chat'
  // The request identity and original input are recorded before anything is sent.
  // 请求标识与原始输入在发送之前记录。
  turn.clientRequestId ??= turn.id
  turn.attachmentIds ??= []
  turn.serverError = undefined
  if (uploads.length) pendingUploads.set(turn.id, uploads)
  const controller = beginSessionRequest(target.id, turn.id)
  workError.value = ''
  const startedAt = performance.now()
  let failed = false
  let completed = false
  let failure: unknown
  try {
    if (!target.apiThreadId) {
      const input = { mode: agentMode, title: target.title }
      const thread = await workRequest<{ thread_id: string }>('/threads', 'POST', {
        ...input, workspace_id: sessionWorkspace(target),
      }, { signal: controller.signal })
      target.apiThreadId = thread.thread_id
    }
    const attachmentIds = [...turn.attachmentIds]
    turn.attachmentIds = attachmentIds
    for (const [index, file] of uploads.entries()) {
      // Ids recorded by an earlier attempt are reused instead of uploaded twice.
      // 复用此前尝试记录的附件 ID，不重复上传同一文件。
      if (index < attachmentIds.length) continue
      const attachment = await uploadAttachment(target.apiThreadId, file, controller.signal, fileRequestId(turn, file, index))
      attachmentIds.push(attachment.id)
      // Record each id as soon as its own upload succeeds.
      // 每个附件上传成功后立即记录其 ID。
      turn.attachmentIds = [...attachmentIds]
    }
    if (attachmentIds.length >= turn.files.length) pendingUploads.delete(turn.id)
    const result = await runStream(target.id, '/chat', {
      stream: true,
      // The turn's own id is the request identity, so a resend cannot fork a second run.
      // 轮次自身的 ID 就是请求标识，重发无法创建第二个运行。
      client_request_id: turn.clientRequestId ?? turn.id,
      attachment_ids: attachmentIds,
      references: (turn.references ?? []).map(referencePayload),
      model: turn.model === 'auto' ? undefined : turn.model,
      reasoning_effort: turn.reasoningEffort,
      thread_id: target.apiThreadId, message: turn.prompt, mode: agentMode,
      project_id: sessionWorkspace(target) === 'personal' ? undefined : sessionWorkspace(target),
      personalization_enabled: turn.memory, approval_policy: turn.work?.approval === 'every' ? 'every' : 'ask',
    }, turn, controller.signal)
    turn.activityMs = performance.now() - startedAt
    applyWorkReply(target, turn, result)
    completed = !('approval_id' in result)
  } catch (cause) {
    failed = true
    failure = cause
    turn.serverError = controller.signal.aborted
      ? t('Run stopped. Use /retry to resume.', '已停止运行，可使用 /retry 恢复。')
      : cleanupConflict(cause) ? cleanupConflictMessage()
        : cause instanceof Error ? cause.message : t('Could not get a reply.', '无法获取回复。')
    if (!disposed && target.id === activeSession.value && !draft.value && !files.value.length) {
      draft.value = turn.prompt
      files.value = uploads
      selectedReferences.value = [...(turn.references ?? [])]
    }
    if (target.apiThreadId) await refreshReview(target)
  } finally {
    finishSessionRequest(target.id, controller)
    if (failed && target.apiThreadId) await syncThreadMessages(target).catch(() => {})
  }
  if (failed) markResendable(target, turn, failure)
  return completed
}
/**
 * Approve or reject the pending tool review and continue the same run.
 * 批准或拒绝待处理的工具审批，并继续同一运行。
 *
 * @param approved - Whether the user approved the paused actions. / 用户是否批准了暂停的操作。
 */
async function resolveReview(approved: boolean) {
  const target = session.value
  const review = target?.pendingReview
  if (!target?.apiThreadId || !review || workBusy.value || runningSessions.has(target.id) || archived.value) return
  // The review belongs to its own run id; never borrow the last turn by position.
  // 审批属于其自身的运行标识，绝不按位置借用最后一个轮次。
  const turn = turnForRun(target, review.run_id) ?? reviewTurn(target, review)
  if (!turn) {
    showWorkError(new Error(t('Refresh the conversation before reviewing these actions.', '请先刷新会话，再审查这些操作。')))
    return
  }
  activityOpen.value.delete(turn.id)
  const controller = beginSessionRequest(target.id, turn.id)
  workError.value = ''
  turn.serverError = undefined
  const startedAt = performance.now()
  try {
    const result = await runStream(target.id,
      threadPath(target.apiThreadId) + '/approval/' + encodeURIComponent(review.approval_id) + '?stream=true',
      { approved }, turn, controller.signal,
    )
    turn.activityMs = (turn.activityMs ?? 0) + performance.now() - startedAt
    applyWorkReply(target, turn, result)
  } catch (cause) {
    turn.serverError = cleanupConflict(cause) ? cleanupConflictMessage()
      : cause instanceof Error ? cause.message : t('Could not resume the Agent.', '无法继续执行 Agent。')
    await refreshReview(target)
  } finally {
    finishSessionRequest(target.id, controller)
  }
}
/** Start a fresh session in the current mode and focus the composer. / 以当前模式新建会话并聚焦输入框。 */
function createSession() {
  newChat(mode.value)
  historyOpen.value = false
  void nextTick(() => composer.value?.focus())
}
/**
 * Whether a turn currently represents the in-flight agent run.
 * 判断某个轮次是否对应当前正在执行的 Agent 运行。
 *
 * @param turn - Turn to test. / 待判断的轮次。
 * @returns True while the run is streaming or waiting on approval. / 运行流式执行或等待审批时为 true。
 */
function workRunning(turn: Turn) {
  const owner = runningTurnIds[activeSession.value]
  if (owner) return runningSessions.has(activeSession.value) && owner === turn.id && !turn.serverReply
  const runningId = pendingReview.value?.run_id
  return runningSessions.has(activeSession.value) && !turn.serverReply &&
    (runningId ? turn.serverRunId === runningId : turns.value.at(-1)?.id === turn.id)
}
/**
 * Whether a turn is paused on the current tool review.
 * 判断某个轮次是否正等待当前工具审批。
 *
 * @param turn - Turn to test. / 待判断的轮次。
 * @returns True when the pending review belongs to this turn. / 待审批属于该轮次时为 true。
 */
function waitingForReview(turn: Turn) {
  return Boolean(turn.serverRunId && pendingReview.value?.run_id === turn.serverRunId)
}
/**
 * Whether the activity trace should be expanded for a turn.
 * 判断某轮次的活动记录是否应展开。
 *
 * @param turn - Turn to test. / 待判断的轮次。
 * @returns True when running, awaiting review or manually opened. / 运行中、等待审批或手动展开时为 true。
 */
function showActivity(turn: Turn) {
  return workRunning(turn) || waitingForReview(turn) || activityOpen.value.has(turn.id)
}
/**
 * Label for the activity disclosure, including run timing when known.
 * 生成活动记录标题，并在可用时显示运行耗时。
 *
 * @param turn - Turn whose activity label is rendered. / 要渲染活动标题的轮次。
 * @returns Localized activity label. / 本地化活动标题。
 */
function activityLabel(turn: Turn) {
  if (waitingForReview(turn) && !workRunning(turn)) return t('Awaiting approval', '等待审批')
  if (workRunning(turn)) return t('Agent is working…', 'Agent 正在处理…')
  if (turn.serverError) return t('Run interrupted', '运行中断')
  if (turn.activityMs === undefined) return t('Activity', '处理记录')
  const seconds = Math.max(1, Math.round(turn.activityMs / 1000))
  return t(`Processed in ${seconds}s`, `已处理（用时 ${seconds} 秒）`)
}
/**
 * Switch between chat and work mode, starting a new session to apply it.
 * 在聊天与工作模式间切换，并新建会话来应用该模式。
 *
 * @param value - Requested conversation mode. / 请求的对话模式。
 */
function switchMode(value: ChatMode) {
  if (mode.value === value) return
  mode.value = value
  createSession()
}

function selectMode(value: ChatMode | 'tother') {
  if (value === 'tother') emit('tother')
  else switchMode(value)
}
/** Clear the draft, attachments and transient composer errors. / 清空草稿、附件与临时输入区错误。 */
function resetDraft() {
  draft.value = ''
  files.value = []
  selectedReferences.value = []
  referenceTextConfirm.value = false
  palette.close()
  workError.value = ''
  confirmClear.value = false
  if (!disposed) scrollToEnd()
}
/**
 * Open a session chosen from the history popover.
 * 打开从历史弹层中选择的会话。
 *
 * @param id - Session id to activate. / 要激活的会话 id。
 */
function openFromHistory(id: string) {
  selectSession(id)
  historyOpen.value = false
}
/** Clear all messages of the active session after confirmation. / 确认后清空当前会话的全部消息。 */
async function clearCurrent() {
  if (!session.value || archived.value || workBusy.value) return
  const id = session.value.id
  pendingSessionActions.add(id)
  try {
    await clearSession(id)
    if (id === activeSession.value) {
      resetDraft()
      historyOpen.value = false
      void nextTick(() => composer.value?.focus())
    }
  } catch (cause) {
    if (id === activeSession.value) showWorkError(cause)
  } finally {
    pendingSessionActions.delete(id)
  }
}
/**
 * Close the history popover when a pointerdown lands outside it.
 * 当指针按在历史弹层之外时关闭该弹层。
 *
 * @param event - Document-level pointerdown event. / 文档级 pointerdown 事件。
 */
function closeMenus(event: PointerEvent) {
  const target = event.target as Node
  if (!composerArea.value?.contains(target)) palette.close()
  if (!historyArea.value?.contains(target)) {
    historyOpen.value = false
    confirmClear.value = false
  }
}
/** Close the history popover and return focus to its trigger. / 关闭历史弹层并将焦点还给触发按钮。 */
function dismissHistory() {
  historyOpen.value = false
  confirmClear.value = false
  historyTrigger.value?.focus()
}
/**
 * Validate and append files chosen by the attachment picker or a drop gesture.
 * 校验并追加附件选择器或拖拽手势选中的文件。
 *
 * @param event - Change event from the hidden file input. / 隐藏文件输入框的 change 事件。
 */
function addFiles(event: Event) {
  const input = event.target as HTMLInputElement
  const selected = Array.from(input.files ?? [])
  input.value = ''
  addFileList(selected)
}

const dragActive = ref(false)
let dragDepth = 0
const SUPPORTED_UPLOAD_EXTENSIONS = new Set([
  '.txt', '.md', '.markdown', '.csv', '.tsv', '.json', '.jsonl', '.yaml', '.yml',
  '.xml', '.log', '.py', '.js', '.ts', '.html', '.css', '.sql', '.toml', '.ini',
  '.docx', '.pdf', '.pptx',
  ...IMAGE_EXTENSIONS,
])

function onPasteImages(event: ClipboardEvent) {
  const clipboard = event.clipboardData
  const images = Array.from(clipboard?.files ?? []).flatMap(file => {
    const extension = CLIPBOARD_IMAGE_EXTENSIONS[file.type]
    if (!extension) return []
    return [isImageAttachment(file.name) ? file
      : new File([file], 'clipboard-image' + extension, { type: file.type })]
  })
  if (!images.length) return
  if (!clipboard?.getData('text/plain')) event.preventDefault()
  addFileList(images)
}

/**
 * Validates count, size and extension, then appends supported files.
 *
 * 校验数量、大小与扩展名，然后追加受支持的文件；不支持的项不会静默进入附件列表。
 *
 * @param selected - Files from the picker or a drag-and-drop gesture. / 选择器或拖拽得到的文件。
 */
function addFileList(selected: File[]) {
  if (!selected.length) return
  if (files.value.length + selected.length > 8) {
    workError.value = t('Attach at most eight files.', '每次最多添加 8 个文件。')
    return
  }
  const unsupported = selected.find(file => !SUPPORTED_UPLOAD_EXTENSIONS.has(uploadExtension(file.name)))
  if (unsupported) {
    workError.value = t(
      `Unsupported file type: ${unsupported.name}. Use PNG, JPEG, WebP, still GIF, PDF, DOCX, PPTX or UTF-8 text.`,
      `不支持的文件类型：${unsupported.name}。请添加 PNG、JPEG、WebP、静态 GIF、PDF、DOCX、PPTX 或 UTF-8 文本。`,
    )
    return
  }
  const images = [...files.value, ...selected].filter(file => isImageAttachment(file.name))
  if (images.some(file => file.size > IMAGE_FILE_LIMIT)) {
    workError.value = t('Each image must be no larger than 5 MiB.', '单张图片不能超过 5 MiB。')
    return
  }
  if (selected.some(file => file.size > 32 * 1024 * 1024)) {
    workError.value = t('Each file must be no larger than 32 MiB.', '单个文件不能超过 32 MiB。')
    return
  }
  if (images.reduce((total, file) => total + file.size, 0) > IMAGE_MESSAGE_LIMIT) {
    workError.value = t('Images must total at most 20 MiB per message.', '每条消息的图片合计不能超过 20 MiB。')
    return
  }
  workError.value = ''
  files.value.push(...selected)
}

/** Shows the drop overlay while a file drag is inside the conversation. / 拖拽进入对话区域时显示覆盖提示。 */
function onDragEnter(event: DragEvent) {
  if (!event.dataTransfer?.types.includes('Files')) return
  event.preventDefault()
  dragDepth += 1
  dragActive.value = true
}

/** Keeps the browser drop target active and shows a copy cursor. / 保持浏览器放置目标并显示复制光标。 */
function onDragOver(event: DragEvent) {
  if (!event.dataTransfer?.types.includes('Files')) return
  event.preventDefault()
  event.dataTransfer.dropEffect = 'copy'
}

/** Hides the overlay when the pointer leaves the conversation region. / 指针离开对话区域时隐藏覆盖层。 */
function onDragLeave() {
  dragDepth = Math.max(0, dragDepth - 1)
  if (dragDepth === 0) dragActive.value = false
}

/** Accepts dropped files and appends them to the pending attachment list. / 接收拖入文件并加入待发送附件。 */
function onDrop(event: DragEvent) {
  event.preventDefault()
  dragDepth = 0
  dragActive.value = false
  addFileList(Array.from(event.dataTransfer?.files ?? []))
}
/**
 * Send on Enter while keeping Shift+Enter and IME composition for new lines.
 * 回车发送，保留 Shift+Enter 与输入法组合状态用于换行。
 *
 * @param event - Keydown event from the composer textarea. / 输入框的键盘事件。
 */
function groupLabel(group: string) {
  const labels: Record<string, [string, string]> = { run: ['Run', '运行'], context: ['Context', '上下文'], model: ['Model', '模型'], artifact: ['Artifacts', '产物'], capability: ['Capabilities', '能力'], ui: ['Interface', '界面'], help: ['Help', '帮助'], folder: ['Folders', '文件夹'], file: ['Files', '文件'], session: ['Conversations', '会话'], plugin: ['Plugins', '插件'] }
  return labels[group] ? t(...labels[group]) : group
}

async function paletteItems(trigger: ComposerTrigger, signal: AbortSignal): Promise<PaletteItem[]> {
  const scope = { workspace: activeWorkspace.value, thread: session.value?.apiThreadId }
  if (trigger.kind === 'argument') {
    const definition = findCommand(trigger.command ?? '')
    const argumentLabels: Record<string, string> = { chat: t('Chat', '聊天'), work: t('Work', '工作'),
      light: t('Light', '浅色'), dark: t('Dark', '深色'), system: t('System', '跟随系统'),
      en: 'English', zh: '简体中文', md: 'Markdown (.md)', docx: 'Word (.docx)' }
    let choices = (definition?.choices ?? []).map(value => ({ value, title: argumentLabels[value] ?? value, description: value }))
    if (trigger.command === 'model') choices = [{ value: 'auto', title: t('Default model', '默认模型'), description: '' }, ...models.value.map(item => ({ value: item.id, title: item.display_name || item.id, description: item.provider }))]
    if (trigger.command === 'workspace') choices = workspaces.value.map(item => ({ value: item.id, title: item.name, description: item.directory ?? '' }))
    return choices.filter(item => (item.title + ' ' + item.value).toLowerCase().includes(trigger.query.toLowerCase()))
      .map(item => ({ id: 'argument:' + item.value, title: item.title, description: item.description,
        group: '/' + trigger.command, icon: 'command', command: definition!.name, argument: item.value }))
  }
  const categories: ReferenceKind[] = ['folder', 'file', 'session', 'plugin']
  const categoryRows = categories.map(kind => ({ id: 'category:' + kind, title: groupLabel(kind),
    description: t('Add a reference', '添加引用'), group: t('References', '引用'), icon: kind, category: kind }))
  const referenceRow = (item: ReferenceItem): PaletteItem => ({ id: referenceKey(item), title: item.label,
    description: item.sublabel ?? '', group: groupLabel(item.kind), icon: item.kind, reference: item })
  if (trigger.kind === 'reference') {
    if (trigger.referenceKind) return (await searchReferences(trigger.referenceKind, trigger.query, scope, signal)).map(referenceRow)
    const results = await Promise.allSettled(categories.map(kind => searchReferences(kind, trigger.query, scope, signal)))
    if (results.every(item => item.status === 'rejected')) throw new Error('Reference suggestions unavailable')
    const found = results.flatMap(item => item.status === 'fulfilled' ? item.value.slice(0, 2).map(referenceRow) : [])
    return trigger.query ? found.slice(0, 8) : [...categoryRows, ...found.slice(0, 4)]
  }
  const candidates = filterCommands(trigger.query).map(item => ({ id: item.id, title: t(...item.title),
    description: commandAvailable(item, command.state.value) ? t(...item.description) : t('Unavailable in the current state', '当前状态不可用'),
    group: groupLabel(item.group), icon: 'command', command: item.name,
    disabled: !commandAvailable(item, command.state.value) }))
  if (trigger.kind !== 'add') return candidates
  const attach = candidates.find(item => item.command === 'attach')!
  let plugins: PaletteItem[] = []
  try { plugins = (await searchReferences('plugin', '', scope, signal)).map(referenceRow) } catch { /* Commands and file upload remain local. / 命令和文件入口仍可使用。 */ }
  const primary = ['new', 'model', 'mode', 'compact', 'export', 'tools', 'plugins', 'help']
  return [{ ...attach, group: t('Add', '添加'), icon: 'file' },
    ...primary.flatMap(name => candidates.filter(item => item.command === name).map(item => ({ ...item, group: t('Commands', '命令') }))),
    ...categoryRows, ...candidates.filter(item => item.command !== 'attach' && !primary.includes(item.command)), ...plugins]
}

async function commitPalette(item: PaletteItem, trigger: ComposerTrigger) {
  workError.value = ''
  if (item.category) {
    const text = '@' + item.category + ':'
    draft.value = trigger.kind === 'add' ? draft.value + (draft.value && !/\s$/.test(draft.value) ? ' ' : '') + text : replaceToken(draft.value, trigger, text)
    await focusComposer(draft.value.length)
    palette.update()
    return
  }
  if (item.reference) {
    if (selectedReferences.value.length >= 8) { showWorkError(new Error(t('Select at most eight references.', '每条消息最多引用 8 项。'))); return }
    if (!selectedReferences.value.some(entry => referenceKey(entry) === referenceKey(item.reference!))) selectedReferences.value.push(item.reference)
    if (trigger.kind !== 'add') draft.value = replaceToken(draft.value, trigger)
    await focusComposer(Math.min(trigger.start, draft.value.length))
    return
  }
  if (item.command) {
    const previous = draft.value
    if (trigger.kind !== 'add') draft.value = replaceToken(draft.value, trigger)
    if (!await command.run(item.command, item.argument ?? '')) draft.value = previous
    if (!['model', 'attach'].includes(item.command) && !command.confirmation.value) await focusComposer(draft.value.length)
  }
}

async function focusComposer(position = draft.value.length) {
  await nextTick()
  composer.value?.focus()
  composer.value?.setSelectionRange(position, position)
}

function askCommandArguments(name: CommandName) {
  draft.value = '/' + name + ' '
  void focusComposer().then(() => {
    if (name === 'rename') command.notice.value = { title: t('Rename conversation', '重命名会话'), lines: [t('Enter the title, then press Enter.', '输入标题后按 Enter。')] }
    else palette.show({ kind: 'argument', command: name, query: '', start: 0, end: draft.value.length })
  })
}

function stopCurrent() {
  const controller = requestControllers.get(activeSession.value)
  if (!controller) throw new Error(t('No active request in this conversation.', '当前会话没有正在运行的请求。'))
  controller.abort()
}

/**
 * Rejects a retry whose attachments were not all uploaded.
 * 拒绝附件未全部上传的重试。
 *
 * @param turn - Turn to retry. / 待重试的轮次。
 * @returns Files recorded for the turn that still need uploading. / 该轮次仍需上传的文件。
 */
function retryUploads(turn: Turn) {
  const uploads = pendingUploads.get(turn.id) ?? []
  // Recorded ids always cover the first files in order, so the longest list decides.
  // 已记录的 ID 总按顺序覆盖前面的文件，因此以更长的列表为准。
  if (Math.max(turn.attachmentIds?.length ?? 0, uploads.length) < turn.files.length) {
    throw new Error(t('Some attachments were not uploaded. Attach the files again before retrying.',
      '部分附件尚未上传，请重新添加文件后再重试。'))
  }
  return uploads
}
/**
 * Resume the saved run of one failing turn with its own identity.
 * 用该失败轮次自己的标识恢复其已保存运行。
 *
 * @param target - Session that owns the turn. / 轮次所属会话。
 * @param turn - Turn whose own run is pending. / 自己的运行处于待处理状态的轮次。
 * @param plan - Resume identity decided from the pending run. / 依据待处理运行确定的恢复标识。
 * @param clearDraft - Whether a retry-restored draft clears on completion. / 重试恢复的草稿是否在完成后清理。
 * @param draftAtStart - Draft captured before the retry. / 重试前捕获的草稿。
 */
async function resumeTurn(target: Session, turn: Turn, plan: Extract<RetryPlan, { action: 'resume' }>,
  clearDraft: boolean, draftAtStart: string) {
  if (!target.apiThreadId) return
  const controller = beginSessionRequest(target.id, turn.id)
  workError.value = ''
  turn.serverError = undefined
  const startedAt = performance.now()
  let restored = false
  try {
    const query = ['stream=true', 'run_id=' + encodeURIComponent(plan.runId)]
    if (plan.checkpointId) query.push('checkpoint_id=' + encodeURIComponent(plan.checkpointId))
    const result = await runStream(target.id,
      threadPath(target.apiThreadId) + '/resume?' + query.join('&'), {}, turn, controller.signal)
    turn.activityMs = (turn.activityMs ?? 0) + performance.now() - startedAt
    applyWorkReply(target, turn, result)
    restored = true
    // A draft restored by the retry clears only once the retried run completed.
    // 重试恢复出的草稿只会在被重试的运行真正完成后清理。
    if (!('approval_id' in result) && clearDraft && !disposed && target.id === activeSession.value &&
      draft.value === draftAtStart) resetDraft()
  } catch (error) {
    turn.serverError = error instanceof Error ? error.message : t('Retry failed.', '重试失败。')
    await refreshReview(target)
    await syncThreadMessages(target).catch(() => {})
    // The archive merge may have replaced the turn with the completed run.
    // 归档合并可能已用已完成的运行替换该轮次。
    const live = turnForRun(target, turn.serverRunId) ?? turn
    // The run may simply have completed before the response was lost.
    // 运行可能已在响应丢失前完成。
    if (live.serverReply) return
    if (error instanceof ApiError && error.code === 'NO_PENDING_RUN') {
      throw new Error(t('No recoverable checkpoint exists. Edit and send the request explicitly.',
        '没有可恢复的检查点，请编辑后明确重新发送请求。'))
    }
    // Keep the saved run and say why it cannot continue right now.
    // 保留已保存的运行，并说明当前无法继续的原因。
    if (error instanceof ApiError && error.code === 'MODEL_UNAVAILABLE') {
      throw new Error(t('This run is waiting to continue, but the original model is currently unavailable. The saved run is kept.',
        '该任务待继续，但原模型当前不可用。已保存的运行仍然保留。'))
    }
    throw error
  } finally {
    finishSessionRequest(target.id, controller)
  }
  // The archive supplies the authoritative prompt, attachment names and references.
  // 归档提供权威原文、附件名称与引用。
  if (restored) await syncThreadMessages(target).catch(error => {
    if (!disposed && target.id === activeSession.value) showWorkError(error)
  })
}
/**
 * Continue this session from its own saved run, or resend a request that never started one.
 * 从本会话自己的已保存运行继续，或重发尚未创建运行的请求。
 *
 * Identity comes from the saved run, never from matching text: only the failing turn's
 * own pending run is resumed, and any earlier failure is resent with the same request id.
 * 身份来自已保存运行而非文本匹配：只恢复失败轮次自己的待处理运行，其余更早的失败复用同一请求标识重发。
 *
 * @param message - Optional edited text used for a new logical request. / 可选的新文本，用于新的逻辑请求。
 */
async function retryCurrent(message: string) {
  const target = session.value
  if (!target || target.pendingReview || runningSessions.has(target.id)) throw new Error(t('No message to retry, or approval is pending.', '没有可重试消息，或当前仍有待审批操作。'))
  const draftAtStart = draft.value
  if (target.apiThreadId) await syncThreadMessages(target)
  const last = turnForRun(target, target.pendingRun?.run_id) ?? target.turns.at(-1)
  if (!last) throw new Error(t('No saved request to resume.', '没有可恢复的已保存请求。'))
  if (target.pendingReview) {
    await refreshReview(target)
    throw new Error(t('Review the pending tool actions before continuing.', '请先审查待处理的工具操作。'))
  }
  const clearRestoredDraft = draftAtStart === last.prompt || parseCommand(draftAtStart)?.name === 'retry'
  const plan = retryPlan(target, last)
  if (plan.action === 'blocked') {
    await refreshReview(target)
    throw new Error(t('Review the pending tool actions before continuing.', '请先审查待处理的工具操作。'))
  }
  if (plan.action === 'resume') {
    if (message) throw new Error(t('Resume the original request first. Edited text cannot replace a checkpoint.', '请先从检查点继续原请求，编辑后的内容不能替换检查点。'))
    await resumeTurn(target, last, plan, clearRestoredDraft, draftAtStart)
    return
  }
  const retryOptions = { memory: settings.personalizedMemory, model: model.value, reasoningEffort: reasoningEffort.value,
    ...(target.mode === 'work' ? { work: { ...work.value } } : {}) }
  const uploads = retryUploads(last)
  if (plan.action === 'new' || message) {
    // A completed turn or edited text starts a new logical request with a fresh identity.
    // 已完成的轮次或编辑后的文本会以新的请求标识开启新的逻辑请求。
    const turn: Turn = { id: crypto.randomUUID(), prompt: message || last.prompt, time: '',
      files: [...last.files], attachmentIds: [...(last.attachmentIds ?? [])], references: last.references,
      ...retryOptions }
    turn.clientRequestId = turn.id
    target.turns.push(turn)
    if (!disposed && target.id === activeSession.value) resetDraft()
    await sendToAgent(target, turn, uploads)
    return
  }
  // The same logical request keeps its identity, so the server returns the same run or a new one.
  // 同一逻辑请求保留其标识，服务端会返回同一运行或开启新的运行。
  last.checkpointId = undefined
  const completed = await sendToAgent(target, last, uploads)
  if (completed && clearRestoredDraft && !disposed && target.id === activeSession.value &&
    draft.value === draftAtStart) resetDraft()
}

async function downloadDocument(artifact: ToolArtifact) {
  try { await downloadArtifact(artifact) } catch (error) { showWorkError(error) }
}

async function confirmCommand() { await command.confirm(); await focusComposer() }
function cancelCommand() { command.confirmation.value = null; void focusComposer() }
function focusReference(index: number) { composerArea.value?.querySelectorAll<HTMLButtonElement>('.composer-references button')[index]?.focus() }

function removeUnresolved() {
  for (const item of unresolvedMentions(draft.value).reverse()) draft.value = draft.value.slice(0, item.start) + draft.value.slice(item.end)
  referenceTextConfirm.value = false
  void focusComposer()
}

function onComposerKey(event: KeyboardEvent) {
  if (palette.keydown(event) || event.isComposing || event.keyCode === 229) return
  if (composer.value?.selectionStart === 0 && composer.value.selectionEnd === 0 && selectedReferences.value.length) {
    if (event.key === 'Backspace') { event.preventDefault(); selectedReferences.value.pop(); return }
    if (event.key === 'ArrowLeft') { event.preventDefault(); focusReference(selectedReferences.value.length - 1); return }
  }
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    submit()
  }
}
</script>

<template>
  <main class="chat-page" :class="{ 'chat-welcome': empty, 'work-mode': mode === 'work' }"
  @dragenter.prevent="onDragEnter" @dragover.prevent="onDragOver" @dragleave.prevent="onDragLeave" @drop.prevent="onDrop">
  <div v-if="dragActive" class="drop-overlay" aria-hidden="true">
    <div>{{ t('Drop files to attach', '松开以添加附件') }}</div>
  </div>
    <section class="conversation" :aria-label="mode === 'work' ? t('Work', '工作') : t('Chat', '聊天')">
      <header class="chat-header">
        <ConversationModes :mode="mode" @select="selectMode" />
        <div v-if="session" class="chat-actions">
          <button v-if="!memoryId" class="chat-icon" type="button" :aria-expanded="panelOpen" :aria-label="t('Context monitor', '上下文监控')" :title="t('Context monitor', '上下文监控')" @click="panelOpen = !panelOpen"><PanelRight /></button>
          <div ref="historyArea" class="history-anchor" @keydown.esc.stop="dismissHistory">
            <button ref="historyTrigger" class="chat-icon" type="button" :aria-expanded="historyOpen" :title="t('History', '历史')" :aria-label="t('History', '历史')" @click="historyOpen = !historyOpen; confirmClear = false"><History /></button>
            <div v-if="historyOpen" class="history-popover">
              <SessionHistory :key="activeWorkspace" @open="openFromHistory" />
              <div v-if="!empty && !archived" class="clear-section">
                <button v-if="!confirmClear" type="button" class="quiet-button" :disabled="workBusy" @click="confirmClear = true"><Trash2 />{{ t('Clear conversation', '清空对话') }}</button>
                <template v-else>
                  <p>{{ t('Clear all messages in this conversation?', '清空当前对话中的所有消息？') }}</p>
                  <button type="button" class="quiet-button" @click="confirmClear = false">{{ t('Cancel', '取消') }}</button>
                  <button type="button" class="accent-button" :disabled="workBusy" @click="clearCurrent">{{ t('Clear', '清空') }}</button>
                </template>
              </div>
            </div>
          </div>
          <button type="button" class="chat-icon" :title="t('New session', '新建会话')" :aria-label="t('New session', '新建会话')" @click="createSession"><SquarePlus /></button>
        </div>
      </header>

      <template v-if="session">
      <ConversationRail v-if="!empty" :turns="turns" :scroller="transcript" />
      <div v-if="!empty" ref="transcript" class="transcript" :aria-label="t('Conversation', '对话记录')">
        <article v-for="turn in turns" :key="turn.id" class="chat-turn" :data-run-id="turn.serverRunId">
          <div class="user-message">
            <div class="user-content"><div class="user-bubble"><MarkdownText v-if="turn.prompt" :text="turn.prompt" /><div v-if="turn.references?.length" class="reference-list"><ReferenceChip v-for="item in turn.references" :key="referenceKey(item)" :item="item" /></div><div v-if="turn.files.length" class="message-files"><FileIcon />{{ turn.files.join(', ') }}</div></div><div class="user-message-footer"><CopyMessage v-if="turn.prompt" :text="turn.prompt" /><time>{{ turn.time }}</time></div></div>
            <UserAvatar />
          </div>
          <div v-if="workRunning(turn) || waitingForReview(turn) || turn.serverReply || turn.serverError || turn.activity?.length" class="assistant-message">
            <img :src="brandAsset('mark.png')" class="assistant-icon" alt="">
            <div class="assistant-content">
              <header><strong>slothy</strong><time>{{ turn.time }}</time></header>
              <p v-if="turn.memoryTrace?.image_input_warning" class="image-input-notice" role="status">
                <ImageIcon aria-hidden="true" />{{ imageNotice(turn.memoryTrace.image_input_warning) }}
              </p>
              <ReasoningTrace
                :text="turn.reasoning || liveReasoning[turn.id] || ''"
                :streaming="workRunning(turn) && !turn.serverReply && !liveReplies[turn.id]"
              />
              <template v-if="turn.activity?.length || turn.toolDecisions?.length || workRunning(turn) || waitingForReview(turn)">
              <button class="activity-trigger" :aria-expanded="showActivity(turn)" :aria-disabled="workRunning(turn) || waitingForReview(turn)" @click="!workRunning(turn) && !waitingForReview(turn) && toggle(activityOpen, turn.id)">
                <component :is="showActivity(turn) ? ChevronDown : ChevronRight" />
                {{ activityLabel(turn) }}
              </button>
              <div class="activity-collapse" :class="{ 'activity-expanded': showActivity(turn) }" :inert="!showActivity(turn)">
                <div class="activity-inner">
                  <div class="activity-trace disclosure-surface disclosure-inset">
                    <RunActivityTrace :items="turn.activity ?? []" :metrics="turn.metrics" :interrupted="Boolean(turn.serverError && !workRunning(turn))" />
                    <p v-if="workRunning(turn) && !turn.activity?.length" class="tool-line"><LoaderCircle class="loading-icon" />{{ t('Waiting for the Agent', '等待 Agent 返回') }}</p>
                    <p v-for="decision in turn.activity?.length ? [] : turn.toolDecisions" :key="decision.id" class="tool-line">
                      {{ decision.approved ? t('Approved', '已批准') : t('Rejected', '已拒绝') }} · {{ decision.names.join(', ') }}
                    </p>
                  </div>
                </div>
              </div>
              </template>
              <p v-if="turn.serverError" class="muted" role="alert">{{ turn.serverError }}</p>
              <button v-if="turn.checkpointId && !workRunning(turn) && !pendingReview && turn.serverRunId === session?.pendingRun?.run_id" type="button" class="outline-button checkpoint-resume" :disabled="archived || workBusy || command.busy.value" @click="command.run('retry')">{{ t('Continue from checkpoint', '从检查点继续') }}</button>
              <MarkdownText v-else-if="turn.serverReply" class="answer" :text="turn.serverReply" previews />
              <MarkdownText v-else-if="liveReplies[turn.id]" class="answer" :text="liveReplies[turn.id] ?? ''" />
              <ChangedFiles v-if="turn.serverReply && !turn.serverError && session?.apiThreadId"
                :thread-id="session.apiThreadId" :activity="turn.activity" />
              <footer v-if="turn.serverReply && !turn.serverError" class="answer-footer">
                <span v-if="turn.memoryReceiptError" role="alert">{{ turn.memoryReceiptError }}</span>
                <button v-for="memory in turn.savedMemories" :key="memory.id" class="text-link" @click="emit('memory', memory.id)">
                  {{ t('Memory saved', '已记住') }} · {{ memory.title }} · {{ memoryScope(memory.scope, t) }}
                </button>
                <button v-if="turn.memorySuggestionIds?.length" class="text-link" @click="emit('memoryReview')">
                  {{ t('Review memory suggestions', '查看记忆建议') }}
                </button>
                <CopyMessage :key="turn.id" :text="turn.serverReply" />
              </footer>
            </div>
          </div>
        </article>
        <section v-if="pendingReview && !archived" ref="reviewPanel" class="tool-review" :class="{ 'tool-review-danger': irreversibleReview }"
          :role="irreversibleReview ? 'alertdialog' : 'region'" :aria-modal="irreversibleReview ? 'false' : undefined" aria-labelledby="tool-review-title" :aria-describedby="irreversibleReview ? 'tool-review-description tool-review-warning' : 'tool-review-description'">
          <h2 id="tool-review-title"><component :is="irreversibleReview ? CircleAlert : ShieldCheck" aria-hidden="true" />{{ irreversibleReview ? t('High-risk action review', '高危操作审查') : t('Review tool actions', '审查工具操作') }}</h2>
          <p id="tool-review-description">{{ t('These actions are paused. Approving runs every action listed below.', '这些操作已暂停。批准后会执行下列所有操作。') }}</p>
          <p v-if="irreversibleReview" id="tool-review-warning" class="tool-review-warning">{{ t('This batch includes irreversible actions. Check the targets and arguments: deleted or replaced content may not be recoverable.', '此批操作包含不可逆操作。请核对目标与参数，删除或覆盖的内容可能无法恢复。') }}</p>
          <ul>
            <li v-for="(call, index) in pendingReview.calls" :key="index">
              <strong>{{ call.name }}</strong>
              <span v-if="callRisk(call)" class="tool-review-risk" :class="{ 'tool-risk-danger': irreversibleCall(call) }"> · {{ riskLabel(callRisk(call), t) }}<strong v-if="irreversibleCall(call)"> · {{ t('High risk · Irreversible', '高危 · 不可逆') }}</strong></span>
              <p v-if="call.review_hint">{{ call.review_hint }}</p>
              <details class="disclosure-surface"><summary>{{ t('View arguments', '查看参数') }}</summary><pre>{{ JSON.stringify(call.arguments, null, 2) }}</pre></details>
            </li>
          </ul>
          <div class="tool-review-actions">
            <button type="button" class="outline-button" :disabled="workBusy" @click="resolveReview(false)">{{ t('Reject', '拒绝') }}</button>
            <button type="button" class="accent-button tool-review-approve" :disabled="workBusy" @click="resolveReview(true)">{{ irreversibleReview ? t('Approve high-risk actions', '批准高危操作') : t('Approve and run', '批准并执行') }}</button>
          </div>
        </section>
      </div>

      <div v-if="!archived" ref="composerArea" class="composer-region">
        <ConversationWelcome v-if="empty" :title="mode === 'work' ? t('What should we work on?', '我们要做什么？') : t('What’s on your mind?', '今天想聊点什么？')" />
        <section v-if="command.confirmation.value" ref="confirmationArea" class="composer-command-card" role="region" :aria-label="command.confirmation.value.title">
          <strong>{{ command.confirmation.value.title }}</strong><p>{{ command.confirmation.value.description }}</p>
          <div><button type="button" class="quiet-button" @click="cancelCommand">{{ t('Cancel', '取消') }}</button><button type="button" class="quiet-button" @click="confirmCommand">{{ t('Confirm', '确认') }}</button></div>
        </section>
        <section v-if="referenceTextConfirm" class="composer-command-card" role="region" :aria-label="t('Unresolved references', '未解析的引用')">
          <p>{{ t('Some @ references have not been selected. Send them as ordinary text?', '有尚未选择的 @ 引用，是否作为普通文本发送？') }}</p>
          <div><button type="button" class="quiet-button" @click="referenceTextConfirm = false">{{ t('Cancel', '取消') }}</button><button type="button" class="quiet-button" @click="removeUnresolved">{{ t('Remove', '移除') }}</button><button type="button" class="quiet-button" @click="referenceTextConfirm = false; submit(true)">{{ t('Send as text', '作为文本发送') }}</button></div>
        </section>
        <section v-if="command.notice.value" class="composer-command-card composer-command-notice" role="status">
          <header><strong>{{ command.notice.value.title }}</strong><button type="button" class="chat-icon" :aria-label="t('Dismiss', '关闭')" @click="command.notice.value = null"><X /></button></header>
          <ul><li v-for="(line, index) in command.notice.value.lines" :key="index">{{ line }}</li></ul>
          <button v-for="artifact in command.notice.value.artifacts" :key="artifact.id" type="button" class="quiet-button" @click="downloadDocument(artifact)"><FileIcon />{{ artifact.name }} · {{ artifact.bytes }} B</button>
        </section>
        <ComposerBox ref="composerBox" v-model="draft" v-model:model-id="model"
          :models="models" :selected-model="selectedModel" :reasoning-effort="reasoningEffort" @effort="setReasoningEffort"
          :class="{ 'composer-with-files': files.length || selectedReferences.length }"
          :placeholder="mode === 'work' ? t('Ask slothy to work…', '使用 slothy 工作…') : t('Ask slothy…', '询问 slothy…')"
          :label="t('Message slothy', '发消息给 slothy')" :input-attrs="composerInputAttrs" :submit-label="t('Send message', '发送消息')"
          :submit-disabled="workBusy || command.busy.value || Boolean(pendingReview) || !canSend" @submit="submit()">
          <template #before-input>
            <ComposerPalette v-if="palette.trigger.value" :items="palette.items.value" :selected="palette.selected.value" :loading="palette.loading.value" :failed="palette.failed.value" :title="paletteTitle" @choose="palette.choose" @hover="palette.selected.value = $event" />
            <div v-if="selectedReferences.length" class="reference-list composer-references"><ReferenceChip v-for="(item, index) in selectedReferences" :key="referenceKey(item)" :item="item" removable @remove="selectedReferences.splice(index, 1); focusComposer()" @keydown.right.prevent="focusComposer(0)" @keydown.left.prevent="focusReference(Math.max(0, index - 1))" /></div>
          </template>
          <template #after-input>
            <ul v-if="files.length" class="attachment-list">
              <li v-for="(file, index) in files" :key="index">
                <img v-if="imagePreviews.has(file)" :src="imagePreviews.get(file)" class="attachment-preview" alt="">
                <span>{{ file.name }}</span>
                <button type="button" class="quiet-button" :aria-label="t('Remove attachment', '移除附件')" @click="files.splice(index, 1)"><X /></button>
              </li>
            </ul>
          </template>
          <template #default>
            <input ref="fileInput" type="file" :accept="[...SUPPORTED_UPLOAD_EXTENSIONS].join(',')" multiple hidden @change="addFiles">
            <button class="chat-icon composer-add" type="button" :title="t('Commands, files and references', '命令、文件与引用')" :aria-label="t('Commands, files and references', '命令、文件与引用')" :aria-expanded="palette.trigger.value?.kind === 'add'" aria-controls="composer-palette-list" @pointerdown.prevent @click="palette.toggleAdd"><Plus /></button>
            <label v-if="mode === 'work'" class="composer-select approval-select">
              <ShieldCheck aria-hidden="true" />
              <select v-model="work.approval" :aria-label="t('Approval mode', '审批模式')">
                <option value="ask">{{ t('Ask me to approve', '询问我的批准') }}</option>
                <option value="every">{{ t('Approve each action', '逐项批准') }}</option>
              </select>
            </label>
          </template>
          <template v-if="requestControllers.has(activeSession) && runningSessions.has(activeSession)" #submit>
            <button class="voice-button" type="button" :aria-label="t('Stop run', '停止运行')" @click="stopCurrent"><Square /></button>
          </template>
        </ComposerBox>
        <p v-if="imagePreviews.size && selectedModel?.image_input !== true" class="image-input-notice" role="status">
          <ImageIcon aria-hidden="true" />
          {{ selectedModel?.image_input === false
            ? t('This model cannot understand images. You can send the text or switch models.', '当前模型无法理解图片。可继续发送文字，或切换模型。')
            : t('Image support will be checked when you send.', '发送时将检测当前模型能否理解图片。') }}
        </p>
        <ConversationStats :turns="turns" />
        <p v-if="workError" class="voice-status" role="alert">{{ workError }}</p>
        <p v-else-if="workBusy" class="voice-status" role="status">{{ t('Working…', '正在处理…') }}</p>
      </div>
      <p v-else class="archived-notice">{{ t('Archived session', '已归档会话') }}</p>
      </template>
      <p v-else class="conversation-empty">{{ t('Select a session or start a new one.', '选择一个会话或新建') }}</p>
    </section>
    <AgentContextPanel v-if="panelOpen && (session || memoryId)" :session="session" :memory-id="memoryId"
      @graph="id => emit('graph', id)" @evidence="(thread, run) => emit('evidence', thread, run)" @close="closePanel" />
  </main>
</template>

<style scoped>
.reference-list { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.composer-references { width: 100%; margin: 6px 6px 0; }
.composer-command-card { padding: 16px 18px; margin-bottom: 10px; border-radius: 16px; background: var(--neutral); font-size: 13px; }
.composer-command-card p { margin: 7px 0 12px; color: var(--muted); line-height: 1.6; }
.composer-command-card > div, .composer-command-card header { display: flex; align-items: center; justify-content: flex-end; gap: 10px; }
.composer-command-card header { justify-content: space-between; }
.composer-command-notice { max-height: 260px; overflow: auto; }
.composer-command-notice ul { padding-left: 18px; line-height: 1.8; }
.composer-command-card strong { font-weight: 500; }
.drop-overlay { position: absolute; inset: 12px; z-index: 30; display: grid; place-items: center; border: 2px dashed var(--accent); border-radius: var(--radius-surface); background: color-mix(in srgb, var(--surface) 82%, transparent); color: var(--ink); font-size: var(--type-section); pointer-events: none; }
.drop-overlay > div { padding: 10px 18px; border-radius: 999px; background: var(--accent-ink); color: var(--surface); }
.attachment-preview { width: 48px; height: 36px; flex: none; object-fit: cover; border-radius: var(--radius); }
.image-input-notice { display: flex; align-items: start; gap: 8px; margin-block: 8px; color: var(--muted); font-size: var(--type-sm); }
.image-input-notice svg { width: 16px; height: 16px; flex: none; }
</style>
