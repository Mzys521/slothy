import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import ts from 'typescript'

const code = ts.transpileModule(readFileSync(new URL('../src/tother/workbench.ts', import.meta.url), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText
const { layoutRun, connectionIssue, draftFromRun, validDraft, canResumeRun } = await import(
  'data:text/javascript;base64,' + Buffer.from(code).toString('base64')
)
const task = (key, depends_on = []) => ({
  key, depends_on, title: key, instruction: 'Verify this item', agent_id: 'reviewer',
  deliverable: 'text', reference_files: null,
})

test('places parallel tasks in a stable column and joins them at the longest dependency rank', () => {
  const tasks = [task('deliver', ['scan', 'clarify']), task('scan'), task('clarify', ['context']), task('context')]
  const graph = layoutRun(tasks)
  const point = id => graph.nodes.find(node => node.id === id)
  assert.equal(point('task:scan').x, point('task:context').x)
  assert.ok(point('task:scan').y < point('task:context').y)
  assert.ok(point('task:clarify').x < point('task:deliver').x)
  assert.ok(point('task:deliver').x < point('report').x)
  assert.deepEqual(graph.edges.map(edge => [edge.from, edge.to]), [
    ['task:scan', 'task:deliver'], ['task:clarify', 'task:deliver'], ['task:deliver', 'report'],
    ['goal', 'task:scan'], ['task:context', 'task:clarify'], ['goal', 'task:context'],
  ])
  assert.deepEqual(layoutRun(tasks.map(item => ({ ...item, status: 'working', attempt_id: 'new' }))), graph)
})

test('rejects invalid dependencies and returns a list fallback for unrenderable history', () => {
  const tasks = [task('collect'), task('check', ['collect']), task('write', ['check'])]
  assert.equal(connectionIssue(tasks, 'collect', 'collect'), 'self')
  assert.equal(connectionIssue(tasks, 'collect', 'check'), 'duplicate')
  assert.equal(connectionIssue(tasks, 'write', 'collect'), 'cycle')
  assert.equal(connectionIssue(tasks, 'missing', 'collect'), 'missing')
  assert.equal(connectionIssue(tasks, 'collect', 'write'), null)
  assert.equal(layoutRun([task('collect', ['missing'])]), null)
  assert.equal(layoutRun([task('collect', ['write']), task('write', ['collect'])]), null)
  assert.equal(layoutRun([task('collect'), task('collect')]), null)
})

test('draft edits stay isolated from runtime data and validate existing file and participant scope', () => {
  const run = { revision: 3, mode: 'review', objective: 'Review the release', acceptance: '', agent_ids: ['reviewer'],
    reference_files: ['release.md'], file_changes: false,
    tasks: [task('collect'), { ...task('check', ['collect']), reference_files: [] }] }
  const agents = [{ id: 'reviewer', credential_ready: true }]
  const draft = draftFromRun(run)
  assert.equal(draft.revision, 3)
  assert.equal(draft.tasks[0].reference_files, null)
  assert.deepEqual(draft.tasks[1].reference_files, [])
  assert.equal(validDraft(draft, run, agents), true)
  draft.tasks[1].depends_on.push('check')
  assert.equal(validDraft(draft, run, agents), false)
  assert.deepEqual(run.tasks[1].depends_on, ['collect'])
  draft.tasks[1].depends_on.pop()
  draft.tasks[1].reference_files.push('other.md')
  assert.equal(validDraft(draft, run, agents), false)
  draft.tasks[1].reference_files[0] = 'release.md'
  draft.tasks[1].deliverable = 'files'
  assert.equal(validDraft(draft, run, agents), false)
  assert.equal(validDraft(draft, { ...run, file_changes: true }, agents), true)
})

test('keeps an unconfirmed remote dispatch distinct from recoverable tasks', () => {
  const candidate = { ...task('draft'), status: 'unknown', dispatch: {}, stale: false }
  assert.equal(canResumeRun({ status: 'partial', tasks: [candidate] }, [{ id: 'reviewer' }]), false)
  assert.equal(canResumeRun({ status: 'partial', tasks: [candidate] }, [{ id: 'reviewer', local_profile: 'stdio' }]), true)
  assert.equal(canResumeRun({ status: 'partial', tasks: [{ ...candidate, remote_task_id: 'peer-812' }] }, []), true)
})
