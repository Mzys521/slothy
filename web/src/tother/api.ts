import { workRequest } from '../workApi'

export interface Agent {
  id: string
  name: string
  card_url: string
  description: string
  skills: string[]
  requires_token: boolean
  credential_ready: boolean
  revision: number
  local_profile: string | null
  candidate_id: string | null
}

export interface AgentSettings {
  model: string | null
  reasoning_effort: string | null
}

export interface AgentSettingValue {
  value: string
  name: string
  description: string | null
  group: string | null
}

export interface AgentSetting {
  id: string
  current_value: string | null
  options: AgentSettingValue[]
}

export interface AgentOptions {
  model: AgentSetting | null
  reasoning_effort: AgentSetting | null
}

export interface AgentCandidate {
  id: string
  name: string
  source: 'a2a' | 'acp' | 'unsupported'
  origin?: 'builtin' | 'custom' | null
  card_url: string | null
  detail?: string | null
  install_required: boolean
  connected_id: string | null
  unavailable_reason: string | null
}

export type RunStatus = 'planning' | 'draft' | 'running' | 'completed' | 'partial' | 'failed' | 'interrupted' | 'discarded'
export type TaskStatus = 'queued' | 'sending' | 'working' | 'completed' | 'failed' | 'waiting' | 'unknown' | 'interrupted' | 'blocked' | 'skipped' | 'canceled'
export type PlanMode = 'review' | 'quick'
export type TaskAction = 'accept' | 'reject' | 'retry' | 'skip' | 'check' | 'cancel' | 'apply' | 'restore'
export type RunAction = 'approve' | 'discard' | 'draft' | 'resume'
export type ReviewStatus = 'pending' | 'accepted' | 'rejected'
export type FileState = 'pending' | 'applying' | 'applied' | 'restoring' | 'restored'

export interface TaskDraft {
  key: string
  agent_id: string
  title: string
  instruction: string
  depends_on: string[]
  deliverable: 'text' | 'files'
  reference_files: string[] | null
}

export interface DraftUpdate {
  revision: number
  mode: PlanMode
  objective: string
  acceptance: string
  agent_ids: string[]
  tasks?: TaskDraft[]
}

export interface FileChange {
  path: string
  action: 'added' | 'modified' | 'deleted'
  before: string | null
  after: string | null
}

export interface ChangePreview {
  state: FileState
  files: (FileChange & { diff: string })[]
}

export interface DispatchContext {
  global_info: {
    revision: number
    captured_at?: string
    objective: string
    acceptance: string
    constraints: string
    tasks: { key: string; title: string; agent: string; status: TaskStatus; review: ReviewStatus | null }[]
  }
  subtask_info: {
    key: string
    title: string
    objective: string
    deliverable: TaskDraft['deliverable']
    output_contract?: string
    upstream: { key: string; status: TaskStatus; review: ReviewStatus; version: string; summary: string | null; files: FileChange[] }[]
    workspace?: { name?: string; scope: string; inputs: { path: string; sha256: string; content: string }[] }
  }
  upstream: { task_id: string; attempt: string }[]
}

export interface Task extends TaskDraft {
  id: string
  agent_name: string
  status: TaskStatus
  started_at: string | null
  finished_at: string | null
  remote_task_id: string | null
  remote_state: string | null
  result: string | null
  error: string | null
  attempt_id: string | null
  dispatch: DispatchContext | null
  review: ReviewStatus
  stale: boolean
  files: FileChange[]
  agent_settings?: AgentSettings | null
}

export interface Run {
  id: string
  session_id: string
  objective: string
  agent_ids: string[]
  model: string | null
  reasoning_effort: string | null
  status: RunStatus
  created_at: string
  planned_at: string | null
  approved_at: string | null
  finished_at: string | null
  tasks: Task[]
  result: string | null
  error: string | null
  acceptance: string
  mode: PlanMode
  revision: number
  planning_error: string | null
  file_changes: boolean
  reference_files: string[]
  agent_settings?: Record<string, AgentSettings>
}

export interface Session {
  id: string
  title: string
  workspace_id: string
  created_at: string
  status: RunStatus | null
}

export interface SessionDetail extends Session {
  runs: Run[]
}

export function totherRequest<T>(path: string, method = 'GET', body?: object, signal?: AbortSignal) {
  return workRequest<T>('/tother' + path, method, body, { signal })
}

export function sessionPath(sessionId: string) {
  return '/sessions/' + encodeURIComponent(sessionId)
}

export function runPath(run: Run) {
  return sessionPath(run.session_id) + '/runs/' + encodeURIComponent(run.id)
}

export function taskPath(run: Run, task: Task) {
  return runPath(run) + '/tasks/' + encodeURIComponent(task.id)
}

export function awaitingUpdate(run?: Run) {
  return run?.status === 'planning' || run?.status === 'running'
}

export const runStates: Record<RunStatus, [string, string]> = {
  planning: ['Planning', '拆分中'],
  draft: ['Awaiting confirmation', '待确认'],
  running: ['Running', '执行中'],
  completed: ['Completed', '已完成'],
  partial: ['Partial results', '部分完成'],
  failed: ['Failed', '失败'],
  interrupted: ['Interrupted', '已中断'],
  discarded: ['Discarded', '已放弃'],
}

export const taskStates: Record<TaskStatus, [string, string]> = {
  queued: ['Queued', '排队中'],
  sending: ['Sending', '派发中'],
  working: ['Remote task active', '远端任务进行中'],
  completed: ['Returned', '已回传'],
  failed: ['Failed', '失败'],
  waiting: ['Needs input or authorization', '待补充或授权'],
  unknown: ['Delivery unconfirmed', '送达待确认'],
  interrupted: ['Tracking interrupted', '跟踪中断'],
  blocked: ['Waiting for dependencies', '等待上游产物'],
  skipped: ['Skipped', '已跳过'],
  canceled: ['Canceled', '已取消'],
}

export const reviewStates: Record<ReviewStatus, [string, string]> = {
  pending: ['Awaiting review', '待验收'],
  accepted: ['Accepted', '已验收'],
  rejected: ['Returned for changes', '已退回'],
}

export const fileStates: Record<FileState, [string, string]> = {
  pending: ['Staged', '已暂存'],
  applying: ['Application interrupted', '写回中断'],
  applied: ['Applied', '已应用'],
  restoring: ['Restoration interrupted', '恢复中断'],
  restored: ['Restored', '已恢复'],
}
