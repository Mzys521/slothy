import assert from 'node:assert/strict'
import { createSmokeBackend, runSmoke } from './smoke.mjs'

const now = '2026-12-03T01:00:00Z'
const earlier = '2026-12-03T00:59:52Z'
const agent = { id: 'review-agent', name: 'Documentation review', credential_ready: true, local_profile: null }
const workspace = { id: 'project-notes', name: 'Project notes', directory: 'C:\\QA\\Project notes' }
const sessions = [
  { id: 'docs-review', workspace_id: 'personal', title: 'Release documentation', created_at: earlier },
  { id: 'project-review', workspace_id: workspace.id, title: 'Workspace review', created_at: now },
]
const task = (key, title, depends_on = []) => ({
  id: 'initial-' + key, key, title, instruction: 'Verify ' + title.toLowerCase(), depends_on,
  agent_id: agent.id, agent_name: agent.name, deliverable: 'text', reference_files: null,
  status: 'queued', review: 'pending', started_at: null, finished_at: null, remote_task_id: null,
  remote_state: null, result: null, error: null, attempt_id: null, dispatch: null, stale: false, files: [],
})
const tasks = [
  task('collect', 'Read release notes'),
  task('check', 'Verify the launch procedure', ['collect']),
  task('citations', 'Review source links'),
]
const report = '# Documentation review\n\nThe release summary is ready.'
const file = { path: 'release.md', action: 'modified', before: 'old', after: 'new' }
const dispatch = {
  global_info: { revision: 1, captured_at: earlier, objective: 'Review release documentation', acceptance: '', constraints: 'Use approved files.', tasks: [] },
  subtask_info: { key: 'collect', title: tasks[0].title, objective: tasks[0].instruction, deliverable: 'files',
    upstream: [], workspace: { name: 'Personal workspace', scope: 'staged copy', inputs: [{ path: file.path, sha256: 'old', content: 'Old release notes' }] } },
  upstream: [],
}
const common = {
  session_id: sessions[0].id, agent_ids: [agent.id], model: null, reasoning_effort: null,
  objective: 'Review release documentation', acceptance: 'Verify paths and links.',
  created_at: now, planned_at: now, approved_at: null, finished_at: null,
  result: null, error: null, mode: 'review', revision: 1, planning_error: null,
  file_changes: true, reference_files: [file.path], agent_settings: {},
}
const past = {
  ...common, id: 'run-past', status: 'completed', created_at: earlier, finished_at: now, result: report,
  tasks: tasks.map(item => ({ ...item, status: 'completed', started_at: earlier, finished_at: now, result: 'Reviewed.' })),
}
past.tasks[0] = { ...past.tasks[0], deliverable: 'files', files: [file], dispatch, attempt_id: 'current-collect' }
const other = {
  ...common, id: 'run-other', session_id: sessions[1].id, objective: 'Check the workspace readme',
  status: 'completed', finished_at: now, tasks: [{ ...task('readme', 'Read the workspace README'), status: 'completed', result: 'README checked.' }],
}
let current = { ...common, id: 'run-current', status: 'draft', tasks }
let forceConflict = false
let losePoll = false
let delayPoll = false
let pausedPoll
let fileState = 'pending'
let resumed = 0
const saves = [], approvals = [], actions = []

const backend = await createSmokeBackend({ handle: async (request, response) => {
  const url = new URL(request.url, 'http://localhost')
  const prefix = '/api/v1/tother'
  const json = (data, status = 200) => {
    response.writeHead(status, { 'Content-Type': 'application/json' }).end(JSON.stringify(data))
    return true
  }
  if (url.pathname === '/api/v1/workspaces') {
    return json({ items: [{ id: 'personal', name: 'Personal workspace', directory: 'C:\\QA\\Personal' }, workspace], next_offset: null })
  }
  if (!url.pathname.startsWith(prefix)) return false
  if (request.method === 'OPTIONS') {
    response.setHeader('Access-Control-Allow-Methods', 'GET,POST,PUT,OPTIONS')
    response.writeHead(204).end()
    return true
  }
  const endpoint = url.pathname.slice(prefix.length)
  if (endpoint === '/agents') return json([agent])
  const summaries = sessions.map((session, index) => ({ ...session, status: index ? other.status : current.status }))
  if (endpoint === '/sessions') {
    const id = url.searchParams.get('workspace_id')
    return json(id ? summaries.filter(session => session.workspace_id === id) : summaries)
  }
  if (endpoint === '/sessions/' + sessions[0].id) return json({ ...summaries[0], runs: [past, current] })
  if (endpoint === '/sessions/' + sessions[1].id) return json({ ...summaries[1], runs: [other] })
  const [, sessionId, runId, tail = ''] = endpoint.match(/^\/sessions\/([^/]+)\/runs\/([^/]+)\/?(.*)$/) ?? []
  const run = runId === current.id ? current : runId === past.id ? past : runId === other.id ? other : null
  if (!run || run.session_id !== sessionId) return json({ message: 'Run not found' }, 404)
  if (!tail && request.method === 'GET') {
    if (run.id === current.id && losePoll) return json({ message: 'Simulated disconnection' }, 503)
    if (run.id === current.id && delayPoll) {
      await new Promise(resolve => { pausedPoll = resolve })
      delayPoll = false
    }
    return json(run)
  }
  if (tail.endsWith('/changes')) return json({ state: fileState, files: [{ ...file, diff: '-Old release notes\n+Current release notes' }] })
  if (tail.endsWith('/attempts')) return json([{ ...past.tasks[0], attempt_id: 'previous-collect', status: 'failed',
    error: 'Initial source was unavailable.', result: null, dispatch: null }])
  if (tail === 'resume' && request.method === 'POST') {
    resumed += 1
    current = { ...current, status: 'running', error: null, finished_at: null }
    return json(current, 202)
  }
  let body = ''
  for await (const chunk of request) body += chunk
  const payload = body ? JSON.parse(body) : {}
  if (tail === 'draft' && request.method === 'PUT') {
    saves.push(payload)
    if (forceConflict) {
      forceConflict = false
      current = { ...current, revision: current.revision + 1 }
      return json({ code: 'RUN_CHANGED', message: 'A newer draft exists.' }, 409)
    }
    assert.equal(payload.revision, current.revision, 'Must save against the displayed revision')
    current = { ...current, ...payload, revision: current.revision + 1,
      tasks: payload.tasks.map(item => ({ ...task(item.key, item.title, item.depends_on), ...item, id: 'saved-' + item.key })) }
    return json(current)
  }
  if (tail === 'approve' && request.method === 'POST') {
    approvals.push(payload)
    assert.equal(payload.revision, current.revision, 'Must approve the returned revision')
    current = { ...current, status: 'running', approved_at: now, tasks: current.tasks.map((item, index) => index === 0
      ? { ...item, status: 'completed', started_at: earlier, finished_at: now, result: 'Release notes read.' }
      : { ...item, status: index === 1 ? 'working' : 'blocked', remote_task_id: index === 1 ? 'peer-42' : null }) }
    return json(current, 202)
  }
  if (tail.endsWith('/action')) {
    actions.push(payload)
    assert.equal(payload.attempt, 'current-collect')
    if (payload.action === 'apply') fileState = 'applied'
    else if (payload.action === 'restore') fileState = 'restored'
    else return json({ message: 'Unexpected action' }, 422)
    return json(past)
  }
  return json({ message: 'Unexpected fixture endpoint' }, 404)
} })

await runSmoke({ backend, viewport: { width: 1440, height: 900 }, screenshot: process.env.SLOTHY_TOTHER_SCREENSHOT,
  verify: async function () {
    const wait = async (fn, description) => {
      for (let i = 0; i < 180; i++) {
        const value = fn()
        if (value) return value
        await new Promise(resolve => setTimeout(resolve, 30))
      }
      throw Error('Workbench did not reach ' + description)
    }
    const check = (condition, message) => { if (!condition) throw Error(message) }
    const click = label => {
      const button = [...document.querySelectorAll('.run-workbench button')].find(item =>
        [item.textContent.trim(), item.getAttribute('aria-label')].includes(label) && item.getClientRects().length)
      check(button && !button.disabled, 'Unavailable button: ' + label)
      button.click()
    }
    const chooseRun = id => {
      const menu = document.querySelector('.run-history select')
      menu.value = id
      menu.dispatchEvent(new Event('change', { bubbles: true }))
      return wait(() => document.querySelector('.run-workbench')?.dataset.runId === id, id)
    }
    const showNode = id => {
      const node = document.querySelector('[data-node-id="' + id + '"] .node-button')
      check(node, 'Node not found: ' + id)
      node.click()
    }
    const fill = (selector, value) => {
      const input = document.querySelector(selector)
      check(input, 'Editor field not found: ' + selector)
      input.value = value
      input.dispatchEvent(new Event('input', { bubbles: true }))
    }
    window.workbenchQA = { wait, check, click, chooseRun, showNode, fill }
    location.hash = '#tother'
    await wait(() => document.querySelector('.run-workbench[data-run-id="run-current"] .canvas-tools'), 'initial dependency canvas')
    check(document.querySelectorAll('.graph-node').length === 5, 'Expected three tasks and two terminal nodes')
    const dependency = document.querySelector('[data-edge-id="task:citations>report"] .dependency-edge')?.getAttribute('d')
    check(dependency?.match(/[MLHVCSQTA]/g)?.join('') === 'MC', 'Cross-column dependency must use one direct Bézier segment')
    click('编辑计划')
    await wait(() => document.querySelectorAll('[data-output-key]').length === 3, 'editable ports')
    click('关闭详情')
    await wait(() => !document.querySelector('.run-inspector'), 'unobstructed dependency canvas')
    return { initialCanvas: true }
  },
  inspect: async ({ evaluate, command }) => {
    const inspect = fn => evaluate('(' + fn.toString() + ')()')
    const terminal = (id, edgeId, end) => evaluate('(' + async function (nodeId, wireId, incoming) {
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
      const node = document.querySelector('[data-node-id="' + nodeId + '"] .node-button').getBoundingClientRect()
      const edge = document.querySelector('[data-edge-id="' + wireId + '"] .dependency-edge')
      const point = edge.getPointAtLength(incoming ? edge.getTotalLength() : 0).matrixTransform(edge.getScreenCTM())
      const x = node.left + node.width / 2
      const y = node.top + node.height / 2
      const misalignment = Math.min(
        Math.hypot(point.x - node.left, point.y - y), Math.hypot(point.x - node.right, point.y - y),
        Math.hypot(point.x - x, point.y - node.top), Math.hypot(point.x - x, point.y - node.bottom),
      )
      return { x, y, path: edge.getAttribute('d'), marker: edge.getAttribute('marker-end'), misalignment }
    }.toString() + ')(' + [id, edgeId, end].map(value => JSON.stringify(value)).join(',') + ')')
    for (const [id, edge, end, dx, dy] of [
      ['goal', 'goal>task:collect', false, 550, -110],
      ['report', 'task:check>report', true, -345, 110],
    ]) {
      const before = await terminal(id, edge, end)
      assert.ok(before.misalignment < 2 && before.marker, id + ' wire must touch the card')
      const source = { x: before.x, y: before.y }
      const target = { x: source.x + dx, y: source.y + dy }
      await command('Input.dispatchMouseEvent', { type: 'mouseMoved', ...source })
      await command('Input.dispatchMouseEvent', { type: 'mousePressed', ...source, button: 'left', buttons: 1, clickCount: 1 })
      const crossColumnPath = `document.querySelector('[data-edge-id="task:citations>report"] .dependency-edge').getAttribute('d')`
      const unrelated = id === 'goal' ? await evaluate(crossColumnPath) : undefined
      await command('Input.dispatchMouseEvent', { type: 'mouseMoved', ...target, button: 'left', buttons: 1 })
      const moved = await terminal(id, edge, end)
      assert.ok(Math.hypot(moved.x - target.x, moved.y - target.y) < 2,
        id + ' must move with the pointer: ' + JSON.stringify({ target, moved: { x: moved.x, y: moved.y } }))
      assert.ok(moved.path !== before.path && moved.misalignment < 2, id + ' wire must follow the card')
      assert.equal(moved.path.match(/[MLHVCSQTA]/g)?.join(''), 'MC', id + ' wire must stay direct during drag')
      if (unrelated) assert.equal(await evaluate(crossColumnPath), unrelated, 'Moving another card must leave the curve in place')
      await command('Input.dispatchMouseEvent', { type: 'mouseReleased', ...target, button: 'left', clickCount: 1 })
      assert.ok(await evaluate("!document.querySelector('.run-inspector')"), 'Dragging must not open details')
    }
    await inspect(() => window.workbenchQA.click('重排'))

    const drag = async (from, to) => {
      const points = await evaluate('(' + async function (fromKey, toKey) {
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
        const center = (selector, attribute) => {
          const rect = document.querySelector(selector).getBoundingClientRect()
          const x = Math.round(rect.x + rect.width / 2), y = Math.round(rect.y + rect.height / 2)
          const hit = document.elementFromPoint(x, y)
          return { x, y, port: hit?.closest('[' + attribute + ']')?.getAttribute(attribute), hit: hit?.className?.baseVal ?? hit?.className }
        }
        return [center('[data-output-key="' + fromKey + '"]', 'data-output-key'), center('[data-input-key="' + toKey + '"]', 'data-input-key')]
      }.toString() + ')(' + JSON.stringify(from) + ',' + JSON.stringify(to) + ')')
      assert.deepEqual(points.map(point => point.port), [from, to], 'Ports must be reachable: ' + JSON.stringify(points))
      const [source, target] = points.map(({ x, y }) => ({ x, y }))
      await command('Input.dispatchMouseEvent', { type: 'mouseMoved', ...source })
      await command('Input.dispatchMouseEvent', { type: 'mousePressed', ...source, button: 'left', buttons: 1, clickCount: 1 })
      assert.ok(await evaluate("!!document.querySelector('.connection-preview')"), 'Dragging must preview the connection')
      await command('Input.dispatchMouseEvent', { type: 'mouseMoved', ...target, button: 'left', buttons: 1 })
      await command('Input.dispatchMouseEvent', { type: 'mouseReleased', ...target, button: 'left', clickCount: 1 })
    }

    await drag('check', 'collect')
    await inspect(async function () {
      await window.workbenchQA.wait(() => document.querySelector('.run-error')?.textContent.includes('循环依赖'), 'cycle rejection')
    })
    await drag('collect', 'citations')
    await inspect(async function () {
      const { wait, click } = window.workbenchQA
      const connector = '[data-edge-id="task:collect>task:citations"]'
      const hit = await wait(() => document.querySelector(connector + ' .edge-hit'), 'dragged dependency')
      hit.dispatchEvent(new MouseEvent('click', { bubbles: true }))
      await wait(() => [...document.querySelectorAll('.run-toolbar button')].some(button => button.textContent.trim() === '移除连线'), 'selected dependency')
      click('移除连线')
      await wait(() => !document.querySelector(connector), 'removed dependency')
    })
    await drag('collect', 'citations')
    await inspect(async function () {
      const { wait, check, click, chooseRun, fill } = window.workbenchQA
      await wait(() => document.querySelector('[data-edge-id="task:collect>task:citations"]'), 'recreated dependency')
      click('＋ 添加任务')
      await wait(() => document.querySelector('.plan-fields input[maxlength="120"]'), 'new task field')
      fill('.plan-fields input[maxlength="120"]', 'Check the local changelog')
      fill('.plan-fields textarea[maxlength="3500"]', 'Compare versions before release.')
      click('列表')
      await wait(() => document.querySelectorAll('.task-row').length === 4, 'shared draft list')
      check(document.querySelector('.task-row[aria-pressed="true"]').textContent.includes('Check the local changelog'), 'View toggle lost the selected draft node')
      await chooseRun('run-past')
      await chooseRun('run-current')
      await wait(() => [...document.querySelectorAll('.graph-node')].some(node => node.textContent.includes('Check the local changelog')), 'unsaved draft after history switch')
      check([...document.querySelectorAll('.run-header-actions button')].some(button => button.textContent.trim() === '确认派发' && button.disabled), 'Dirty draft could be dispatched')
    })
    assert.equal(saves.length, 0, 'Edits must stay local until Save')
    forceConflict = true
    await inspect(async function () {
      const { wait, check, click, showNode, fill } = window.workbenchQA
      click('保存草稿')
      await wait(() => [...document.querySelectorAll('.run-notice button')].some(button => button.textContent.trim() === '载入最新版本'), 'revision conflict')
      check([...document.querySelectorAll('.graph-node')].some(node => node.textContent.includes('Check the local changelog')), 'Conflict discarded local edits')
      click('载入最新版本')
      await wait(() => !document.querySelector('.run-notice button'), 'reloaded draft')
      click('编辑计划')
      showNode('task:check')
      await wait(() => document.querySelector('.plan-fields input[maxlength="120"]'), 'task editor')
      fill('.plan-fields input[maxlength="120"]', 'Verify the desktop launch')
      await wait(() => [...document.querySelectorAll('.run-toolbar button')].some(button => button.textContent.trim() === '保存草稿' && !button.disabled), 'editable revision')
      click('保存草稿')
      await wait(() => [...document.querySelectorAll('.run-header-actions button')].some(button => button.textContent.trim() === '确认派发' && !button.disabled), 'saved draft')
      check(document.querySelector('[data-node-id="task:check"] .node-button').getAttribute('aria-pressed') === 'true', 'Save changed the selected node')
      click('确认派发')
      await wait(() => document.querySelector('.run-state[data-state="running"]'), 'approved execution')
    })
    assert.deepEqual(saves.map(save => save.revision), [1, 2])
    assert.deepEqual(saves[0].tasks.find(item => item.key === 'citations').depends_on, ['collect'])
    assert.deepEqual(approvals.map(approval => approval.revision), [3])

    losePoll = true
    await inspect(async function () {
      await window.workbenchQA.wait(() => document.querySelector('.run-notice[role="status"]')?.textContent.includes('正在重连'), 'reconnecting notice')
    })
    losePoll = false
    current = { ...current, status: 'interrupted', finished_at: now, error: 'Local tracking was interrupted.' }
    await inspect(async function () {
      const { wait, click, check, chooseRun, showNode } = window.workbenchQA
      await wait(() => document.querySelector('.run-state[data-state="interrupted"]'), 'interrupted run')
      const transform = document.querySelector('.canvas-sheet').style.transform
      click('继续执行')
      await wait(() => document.querySelector('.run-state[data-state="running"]'), 'resumed run')
      check(document.querySelector('.canvas-sheet').style.transform === transform, 'Resume reset the viewport')
      check(document.querySelector('[data-node-id="task:collect"]').textContent.includes('已回传'), 'Resume lost completed status')
      await chooseRun('run-past')
      showNode('task:collect')
      await wait(() => document.querySelector('.task-detail'), 'historical task details')
      click('输入')
      await wait(() => document.querySelector('.dispatch-context'), 'dispatch context')
      check(document.querySelector('.run-inspector').textContent.includes('Personal workspace'), 'Missing dispatched workspace scope')
      click('输出')
      await wait(() => document.querySelector('.file-review'), 'file review tab')
      click('审阅文件 · 1')
      await wait(() => document.querySelector('.file-diff pre')?.textContent.includes('+Current release notes'), 'file preview')
      click('确认并应用')
      await wait(() => document.querySelector('.file-review')?.textContent.includes('已应用'), 'applied file state')
      click('恢复文件')
      await wait(() => document.querySelector('.task-detail [role="group"][aria-label="确认操作"]'), 'restore confirmation')
      click('确认')
      await wait(() => document.querySelector('.file-review')?.textContent.includes('已恢复'), 'restored file state')
      click('尝试记录')
      await wait(() => document.querySelector('.task-history')?.textContent.includes('Initial source was unavailable.'), 'archived attempt')
      showNode('report')
      await wait(() => document.querySelector('.run-inspector').textContent.includes('The release summary is ready.'), 'rendered Markdown report')
      let file
      const inspectDownload = event => {
        if (!event.target.download) return
        file = event.target.download
        event.preventDefault()
      }
      document.addEventListener('click', inspectDownload)
      click('保存 Markdown')
      document.removeEventListener('click', inspectDownload)
      check(file === 'tother-run-past.md', 'Report did not export with its expected name')
    })
    assert.equal(resumed, 1)
    assert.deepEqual(actions.map(action => action.action), ['apply', 'restore'])

    await command('Emulation.setFocusEmulationEnabled', { enabled: true })
    await command('Emulation.setDeviceMetricsOverride', { width: 990, height: 735, deviceScaleFactor: 1, mobile: false })
    await inspect(async function () {
      const { wait, click, check } = window.workbenchQA
      const panel = await wait(() => {
        const element = document.querySelector('.run-inspector')
        return element && getComputedStyle(element).position === 'absolute' ? element : null
      }, 'narrow details drawer')
      click('关闭详情')
      click('列表')
      const row = await wait(() => document.querySelector('.task-row'), 'narrow task list')
      await new Promise(resolve => requestAnimationFrame(resolve))
      row.focus()
      check(document.activeElement === row && panel !== document.querySelector('.run-inspector'), 'Task list or drawer focus is broken')
    })
    await command('Input.dispatchKeyEvent', {
      type: 'keyDown', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r', unmodifiedText: '\r',
    })
    await command('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13 })
    await inspect(async function () {
      await window.workbenchQA.wait(() => document.querySelector('.run-inspector .task-detail'), 'keyboard opened task details')
    })
    await command('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
    await command('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
    await inspect(async function () {
      const { wait, check } = window.workbenchQA
      await wait(() => !document.querySelector('.run-inspector'), 'Escape closed task drawer')
      check(document.activeElement?.classList.contains('task-row'), 'Closing the drawer did not restore keyboard focus')
    })

    delayPoll = true
    for (let i = 0; !pausedPoll && i < 80; i++) await new Promise(resolve => setTimeout(resolve, 30))
    assert.ok(pausedPoll, 'The live run stopped polling while a historical run was selected')
    try {
      await inspect(async function () {
        const { wait, check } = window.workbenchQA
        check(document.querySelector('.run-workbench')?.dataset.runId === 'run-past', 'Polling changed the selected historical run')
        const summary = [...document.querySelectorAll('.sidebar-folder summary')].find(item => item.textContent.includes('Project notes'))
        check(summary, 'Workspace picker is absent')
        summary.click()
        await wait(() => document.querySelector('.run-workbench')?.dataset.runId === 'run-other', 'other workspace')
      })
    } finally {
      pausedPoll()
      pausedPoll = undefined
    }
    await inspect(async function () {
      await new Promise(resolve => setTimeout(resolve, 100))
      window.workbenchQA.check(document.querySelector('.run-workbench')?.dataset.runId === 'run-other', 'An old poll overwrote the current workspace')
    })
    await command('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false })
    await inspect(async function () {
      const { wait, chooseRun, showNode } = window.workbenchQA
      const original = await wait(() => [...document.querySelectorAll('.sidebar-session')].find(item => item.textContent.includes('Release documentation')), 'original session')
      original.click()
      await wait(() => document.querySelector('.run-workbench')?.dataset.runId === 'run-current', 'active run on re-entry')
      await chooseRun('run-past')
      showNode('task:collect')
    })
    console.log('Verified Tother canvas editing, revision conflicts, recovery, file review, history and keyboard operation.')
  },
})
