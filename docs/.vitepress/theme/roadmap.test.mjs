import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import {
  milestones,
  states,
  stageProgress,
  overview,
  expandable,
  openBranches,
  toggleBranch,
  visibleNodes,
} from './roadmap.js'
import { branch, treeLayout, treeFlow } from './roadmap-layout.js'

const byId = new Map(milestones.map((node) => [node.id, node]))

test('all milestones form one acyclic graph rooted at Spinal MCP', () => {
  const roots = milestones.filter((n) => !n.from.length).map((n) => n.id)
  assert.deepEqual(roots, ['spinal'])
  const children = (id) => milestones.filter((n) => n.from.includes(id)).map((n) => n.id)
  assert.deepEqual(children('spinal'), ['core', 'ganglia', 'organs'])
  assert.deepEqual(children('ganglia'), ['wired', 'wireless', 'cloud', 'gateway'])
  assert.deepEqual(children('organs'), ['regular', 'special'])
  assert.deepEqual(children('regular'), ['ee05', 'lcd147', 'watcher', 'xiao-cam', 'sticky', 'host-av'])
  assert.deepEqual(children('special'), ['pi', 'ros2'])
  const visited = new Set()
  const visiting = new Set()

  // Follow every parent, including the extra inputs where branches converge.
  function visit(id) {
    if (visited.has(id)) return
    assert.ok(!visiting.has(id), `Cycle at ${id}`)
    visiting.add(id)
    const { from, requires = [], state } = byId.get(id)
    assert.ok(Array.isArray(from), id)
    assert.equal(new Set(from).size, from.length, `Duplicate prerequisite of ${id}`)
    for (const parent of [...from, ...requires]) {
      assert.ok(byId.has(parent), `Unknown prerequisite ${parent} of ${id}`)
      if (state === 'delivered' && !byId.get(parent).category) {
        assert.equal(byId.get(parent).state, 'delivered', `${id} lit before ${parent}`)
      }
      visit(parent)
    }
    visiting.delete(id)
    visited.add(id)
  }
  // With one root, every parent chain must terminate at that root.
  for (const { id } of milestones) visit(id)
})

test('the overview counts visible work and a deep link opens the path to the selected milestone', () => {
  const view = (id, saved = null) => visibleNodes(milestones, openBranches(id, saved))
  const main = view('spinal')
  assert.deepEqual(
    view('spinal', 'none').map((n) => n.id),
    ['spinal', 'core', 'ganglia', 'organs'],
  )
  assert.deepEqual(
    main.filter((n) => n.category).map((n) => n.id),
    ['core', 'ganglia', 'organs', 'regular', 'special'],
  )
  assert.equal(overview(main).total, main.length - 5)
  assert.equal(overview(main).counts.pending, 1)
  const pi = view('pi')
  const robots = view('ros2')
  assert.equal(pi.length - main.length, 3)
  assert.equal(robots.length - main.length, 12)
  assert.equal(overview(robots).counts.pending, 13)
  assert.deepEqual(openBranches('ros2-action', 'none'), new Set(['organs', 'special', 'ros2']))
  assert.deepEqual(view('pi-build', 'core,ganglia,regular,ros2'), milestones)
  assert.deepEqual(openBranches('spinal', null, true), new Set(['ganglia', 'organs', 'regular', 'special']))
  assert.ok(openBranches('memory', null, true).has('core'))
  for (const n of milestones) {
    assert.ok(view(n.id).includes(n), 'Direct link ' + n.id)
    assert.ok(view(n.id, 'none').includes(n), 'Hidden target ' + n.id)
  }
})

test('closing a branch hides only its descendants, reopening shows one level', () => {
  const both = toggleBranch(openBranches('pi'), 'ros2')
  assert.deepEqual(both, expandable)
  const narrow = toggleBranch(both, 'regular')
  assert.deepEqual(
    visibleNodes(milestones, narrow),
    milestones.filter((n) => n.parent !== 'regular'),
  )
  assert.deepEqual(toggleBranch(narrow, 'regular'), both)
  const withoutSpecial = toggleBranch(both, 'special')
  assert.deepEqual(withoutSpecial, new Set(['core', 'ganglia', 'organs', 'regular']))
  const base = toggleBranch(both, 'organs')
  assert.deepEqual(base, new Set(['core', 'ganglia']))
  assert.deepEqual(toggleBranch(base, 'organs'), new Set(['core', 'ganglia', 'organs']))
  assert.deepEqual(toggleBranch(base, 'ganglia'), new Set(['core']))
  assert.deepEqual(toggleBranch(base, 'core'), new Set(['ganglia']))
})

test('explicit layouts override the responsive default', () => {
  assert.equal(treeFlow('auto', 1440, 900), 'wide')
  assert.equal(treeFlow('auto', 1024, 1366), 'down')
  assert.equal(treeFlow('auto', 768, 1024), 'down')
  assert.equal(treeFlow('auto', 709, 811), 'down')
  assert.equal(treeFlow('auto', 640, 900), 'down')
  assert.equal(treeFlow('auto', 639, 900), 'tall')
  assert.equal(treeFlow('auto', 390, 844), 'tall')
  assert.equal(treeFlow('horizontal', 390, 844), 'wide')
  assert.equal(treeFlow('vertical', 1440, 900), 'down')
  assert.equal(treeFlow('vertical', 390, 844), 'tall')
})

test('Spinal is the only origin and every edge advances away from it', () => {
  const { positions } = treeLayout(milestones)
  for (const flow of ['wide', 'tall', 'down']) {
    const axis = flow === 'wide' ? 0 : 1
    const root = positions.get('spinal')[flow][axis]
    for (const item of milestones) {
      const point = positions.get(item.id)[flow][axis]
      if (item.id !== 'spinal') assert.ok(root < point, `${flow} origin before ${item.id}`)
      for (const id of item.from) {
        assert.ok(positions.get(id)[flow][axis] < point, `${flow} advances from ${id} to ${item.id}`)
      }
    }
    const first = milestones.filter((n) => n.from.includes('spinal'))
    assert.equal(new Set(first.map((n) => positions.get(n.id)[flow][axis])).size, 1)
  }
})

test('every layout keeps all nodes distinct, in bounds and connected to their parents', () => {
  for (let mask = 0; mask < 2 ** expandable.size; mask++) {
    const saved = [...expandable].filter((_, i) => mask & (1 << i)).join(',')
    const shown = visibleNodes(milestones, openBranches('spinal', saved))
    const { positions: layout } = treeLayout(shown)
    for (const flow of ['wide', 'tall', 'down']) {
      const positions = new Set()
      for (const item of shown) {
        const target = { ...item, ...layout.get(item.id) }
        const [x, y] = target[flow]
        assert.ok(x > 0 && x < 1000 && y > 0 && y < 1000, item.id)
        const point = `${x},${y}`
        assert.ok(!positions.has(point), `${item.id} overlaps another node at ${point} in ${flow}`)
        positions.add(point)
        for (const id of item.from) {
          const parent = byId.get(id)
          const source = { ...parent, ...layout.get(id) }
          const axis = flow === 'wide' ? 0 : 1
          assert.ok(source[flow][axis] < target[flow][axis], id + ' must precede ' + item.id)
          const path = branch(source, target, flow)
          assert.ok(path.startsWith('M' + source[flow].join(',') + ' ') && path.endsWith(' ' + point))
        }
      }
    }
  }
})

test('milestones and checks have unique, addressable fragments', () => {
  const fragments = new Set()
  function add(...parts) {
    for (const part of parts) assert.match(part, /^[a-z0-9]+(?:-[a-z0-9]+)*$/)
    const key = parts.join('--')
    assert.ok(!fragments.has(key), `Duplicate #${key}`)
    fragments.add(key)
  }
  for (const node of milestones) {
    add(node.id)
    for (const item of node.tests ?? []) add(node.id, item.id)
  }
})

function bilingual(value, label) {
  assert.ok(Array.isArray(value) && value.length === 2, label)
  for (const text of value) assert.match(text, /\S/, label)
}

test('active stages track bilingual work and delivery requires all listed checks', () => {
  for (const node of milestones) {
    if (node.category || node.state === 'pending' || node.state === 'retired') {
      assert.equal(stageProgress(node), null)
      continue
    }
    const progress = stageProgress(node)
    assert.ok(progress?.total > 0, node.id)
    for (const item of node.work) {
      assert.equal(typeof item.done, 'boolean', node.id)
      bilingual(item.name, node.id)
    }
    if (node.state === 'delivered') assert.equal(progress.complete, progress.total, node.id)
  }
})

test('counts track checklist changes and exclude retired work from the active total', () => {
  const candidate = { state: 'testing', work: [{ done: true }, { done: false }] }
  const retired = { ...candidate, state: 'retired' }
  const queue = [candidate, retired, { state: 'pending' }]
  assert.deepEqual(stageProgress(candidate), { complete: 1, total: 2 })
  assert.equal(stageProgress(retired), null)
  candidate.work[1].done = true
  assert.deepEqual(stageProgress(candidate), { complete: 2, total: 2 })
  assert.equal(overview(queue).lit, 0)
  candidate.state = 'delivered'
  assert.deepEqual(overview(queue), {
    counts: { pending: 1, research: 0, development: 0, testing: 0, delivered: 1, retired: 1 },
    lit: 1,
    total: 2,
  })
})

test('each milestone has bilingual evidence, acceptance checks and references', () => {
  for (const node of milestones) {
    const { id, tests } = node
    assert.match(node.icon, /\S/, id)
    if (!node.category) bilingual(states[node.state], id)
    bilingual(node.name, id)
    bilingual(node.evidence, id)
    if (tests) {
      assert.ok(tests.length > 0, id)
      for (const item of tests) {
        const key = `${id}--${item.id}`
        bilingual(item.name, key)
        bilingual(item.check, key)
        assert.equal(new URL(item.url).protocol, 'https:', key)
      }
    } else {
      if (!node.category) bilingual(node.check, id)
      bilingual(node.action, id)
      for (const [i, prefix] of ['', '/en'].entries()) {
        const [path, anchor] = (node.link[i] ?? node.link[0]).split('#')
        const file = new URL(`../..${prefix}${path}.md`, import.meta.url)
        const lines = readFileSync(file, 'utf8').split('\n')
        if (anchor) {
          const found = lines.some(
            (line) =>
              /^#+ /.test(line) && (line.endsWith(`{#${anchor}}`) || line.replace(/^#+ /, '') === anchor),
          )
          assert.ok(found, `Missing ${prefix}${path}#${anchor} for ${id}`)
        }
      }
    }
  }
})
