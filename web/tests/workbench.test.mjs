import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import ts from 'typescript'

const code = ts.transpileModule(readFileSync(new URL('../src/tother/workbench.ts', import.meta.url), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
}).outputText
const { offsetPositions, boundsOf, clampCard, nodeWidth, nodeHeight } = await import(
  'data:text/javascript;base64,' + Buffer.from(code).toString('base64')
)

test('keeps drag offsets relative to the latest layout without modifying the base positions', () => {
  const base = [{ id: 'task:a', taskKey: 'a', x: 32, y: 72 }, { id: 'report', x: 320, y: 72 }]
  const offsets = new Map([['task:a', { dx: -40, dy: 120 }]])
  const first = offsetPositions(base, offsets)
  assert.deepEqual(first.get('task:a'), { id: 'task:a', taskKey: 'a', x: -8, y: 192 })
  assert.deepEqual(first.get('report'), base[1])
  assert.equal(base[0].x, 32)
  assert.equal(offsetPositions([{ ...base[0], x: 100 }], offsets).get('task:a').x, 60)
})

test('ignores offsets whose node has been removed', () => {
  const base = [{ id: 'goal', x: 32, y: 32 }]
  const positions = offsetPositions(base, new Map([['task:removed', { dx: 900, dy: 900 }]]))
  assert.deepEqual([...positions.values()], base)
})

test('computes the full node bounds, including negative positions and node dimensions', () => {
  assert.deepEqual(boundsOf([{ x: -40, y: 192 }, { x: 380, y: -12 }]), {
    minX: -40, minY: -12, maxX: 380 + nodeWidth, maxY: 192 + nodeHeight,
  })
  assert.deepEqual(boundsOf([]), { minX: 0, minY: 0, maxX: 0, maxY: 0 })
})

test('keeps a floating card inside the available area and tolerates a tight container', () => {
  const parent = { width: 620, height: 340 }
  const card = { width: 400, height: 140 }
  assert.deepEqual(clampCard({ x: -50, y: 250 }, parent, card), { x: 8, y: 192 })
  assert.deepEqual(clampCard({ x: 90, y: 28 }, parent, card), { x: 90, y: 28 })
  assert.deepEqual(clampCard({ x: 0, y: 30 }, { width: 406, height: 120 }, card), { x: 3, y: 0 })
})
