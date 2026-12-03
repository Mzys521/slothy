import type { Agent, DraftUpdate, Run, TaskDraft } from './api'

export const nodeWidth = 216
export const nodeHeight = 92
export const canvasToolsSpace = 44
export const goalNode = 'goal'
export const reportNode = 'report'

export function taskNode(key: string) {
  return 'task:' + key
}

export interface Point {
  x: number
  y: number
}

export interface NodeOffset {
  dx: number
  dy: number
}

export interface Insets {
  top: number
  right: number
  bottom: number
  left: number
}

interface Size {
  width: number
  height: number
}

export interface GraphNode extends Point {
  id: string
  taskKey?: string
}

export interface GraphEdge {
  id: string
  from: string
  to: string
}

export interface RunGraph {
  nodes: GraphNode[]
  edges: GraphEdge[]
  width: number
  height: number
}

export interface NodeLabel {
  title: string
  owner: string
  state: string
  review?: string
  elapsed?: string
  tone: 'idle' | 'active' | 'positive' | 'warning' | 'error'
}

export function offsetPositions(
  nodes: readonly GraphNode[], offsets: ReadonlyMap<string, NodeOffset>,
): Map<string, GraphNode> {
  return new Map(nodes.map(node => {
    const offset = offsets.get(node.id)
    return [node.id, { ...node, x: node.x + (offset?.dx ?? 0), y: node.y + (offset?.dy ?? 0) }]
  }))
}

export function boundsOf(positions: readonly Point[]) {
  if (!positions.length) return { minX: 0, minY: 0, maxX: 0, maxY: 0 }
  const xs = positions.map(position => position.x)
  const ys = positions.map(position => position.y)
  return {
    minX: Math.min(...xs), minY: Math.min(...ys),
    maxX: Math.max(...xs) + nodeWidth, maxY: Math.max(...ys) + nodeHeight,
  }
}

export function clampCard(position: Point, container: Size, card: Size, margin = 8): Point {
  const fit = (value: number, space: number) => {
    const travel = Math.max(0, space)
    const inset = Math.min(margin, travel / 2)
    return Math.min(travel - inset, Math.max(inset, value))
  }
  return { x: fit(position.x, container.width - card.width), y: fit(position.y, container.height - card.height) }
}

/** Project the current plan onto a stable left-to-right layout. */
export function layoutRun(tasks: TaskDraft[]): RunGraph | null {
  const keys = new Set(tasks.map(task => task.key))
  if (keys.has('') || keys.size !== tasks.length) return null
  const ranks = new Map<string, number>()
  while (ranks.size < tasks.length) {
    let advanced = false
    for (const task of tasks) {
      if (ranks.has(task.key) || !task.depends_on.every(key => ranks.has(key))) continue
      ranks.set(task.key, 1 + Math.max(0, ...task.depends_on.map(key => ranks.get(key)!)))
      advanced = true
    }
    if (!advanced) return null
  }

  const lastRank = Math.max(0, ...ranks.values()) + 1
  const columns: { id: string; taskKey?: string }[][] = Array.from({ length: lastRank + 1 }, () => [])
  columns[0]!.push({ id: goalNode })
  columns[lastRank]!.push({ id: reportNode })
  for (const task of tasks) columns[ranks.get(task.key)!]!.push({ id: taskNode(task.key), taskKey: task.key })

  const inset = 32
  const columnGap = 76
  const rowGap = 28
  const columnHeight = (length: number) => length * (nodeHeight + rowGap) - rowGap
  const innerHeight = Math.max(...columns.map(column => columnHeight(column.length)))
  const nodes = columns.flatMap((column, index) => column.map((node, row) => ({
    ...node,
    x: inset + index * (nodeWidth + columnGap),
    y: inset + (innerHeight - columnHeight(column.length)) / 2 + row * (nodeHeight + rowGap),
  })))
  const edges: GraphEdge[] = []
  const parents = new Set(tasks.flatMap(task => task.depends_on))
  const connect = (from: string, to: string) => edges.push({ id: from + '>' + to, from, to })
  for (const task of tasks) {
    const target = taskNode(task.key)
    const upstream = new Set(task.depends_on)
    if (!upstream.size) connect(goalNode, target)
    for (const key of upstream) connect(taskNode(key), target)
    if (!parents.has(task.key)) connect(target, reportNode)
  }
  return {
    nodes, edges,
    width: 2 * inset + columns.length * nodeWidth + lastRank * columnGap,
    height: 2 * inset + innerHeight,
  }
}

export function connectionIssue(tasks: TaskDraft[], from: string, to: string) {
  const byKey = new Map(tasks.map(task => [task.key, task]))
  const upstream = byKey.get(from)
  const downstream = byKey.get(to)
  if (!upstream || !downstream) return 'missing'
  if (from === to) return 'self'
  if (downstream.depends_on.includes(from)) return 'duplicate'
  const visited = new Set<string>()
  function reachesTarget(key: string): boolean {
    if (key === to) return true
    if (visited.has(key)) return false
    visited.add(key)
    return byKey.get(key)?.depends_on.some(reachesTarget) ?? false
  }
  return upstream.depends_on.some(reachesTarget) ? 'cycle' : null
}

export function draftFromRun(run: Run): DraftUpdate & { tasks: TaskDraft[] } {
  return {
    revision: run.revision, mode: run.mode, objective: run.objective, acceptance: run.acceptance,
    agent_ids: [...run.agent_ids],
    tasks: run.tasks.map(({ key, title, instruction, agent_id, depends_on, deliverable, reference_files }) => ({
      key, title, instruction, agent_id, depends_on: [...new Set(depends_on)], deliverable,
      reference_files: reference_files == null ? null : [...reference_files],
    })),
  }
}

export function validDraft(draft: DraftUpdate, run: Run, agents: Agent[]) {
  const tasks = draft.tasks ?? []
  const available = new Set(agents.filter(agent => agent.credential_ready).map(agent => agent.id))
  const participants = new Set(draft.agent_ids)
  return Boolean(draft.objective.trim()) && participants.size >= 1 && participants.size <= 6
    && draft.agent_ids.every(id => available.has(id))
    && tasks.length >= 1 && tasks.length <= 6
    && tasks.every(task => task.title.trim() && task.instruction.trim()
      && participants.has(task.agent_id)
      && (task.deliverable !== 'files' || run.file_changes)
      && (task.reference_files ?? []).every(path => run.reference_files.includes(path)))
    && layoutRun(tasks) !== null
}

export function canResumeRun(run: Run, agents: Agent[]) {
  return run.status === 'interrupted'
    || ['partial', 'failed'].includes(run.status) && run.tasks.some(task =>
      ['interrupted', 'waiting', 'unknown'].includes(task.status)
      && (task.remote_task_id || task.dispatch && !task.stale
        && agents.some(agent => agent.id === task.agent_id && agent.local_profile)))
}
