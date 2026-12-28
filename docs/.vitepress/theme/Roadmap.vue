<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { withBase } from 'vitepress'
import {
  milestones,
  states,
  overview,
  stageProgress,
  expandable,
  openBranches,
  toggleBranch,
  visibleNodes,
} from './roadmap.js'
import { branch, treeLayout, treeFlow } from './roadmap-layout.js'
import { tracks } from './ros2-roadmap.js'

const props = defineProps({ english: Boolean })
const tr = (zh, en) => (props.english ? en : zh)
const pick = ([zh, en]) => tr(zh, en || zh)
const href = (path) => withBase(tr('', '/en') + path)
const initial = 'spinal'
// Leave room to see both organ families on a narrow first visit.
const compactDefault = typeof window !== 'undefined' && window.innerWidth < 640
const layouts = {
  auto: ['自动', 'Auto'],
  horizontal: ['横向', 'Horizontal'],
  vertical: ['纵向', 'Vertical'],
}
const layout = ref('auto')
const flow = ref('wide')
const layoutKey = 'spinal.roadmap.layout'
let resizeFrame
let reflowTimer
const tree = ref(null)
const inspector = ref(null)
const folded = ref(true)
const selection = ref(initial)
const testId = ref('')
const hover = ref('')
const spotlight = ref('')
const shortStage = {
  pending: 'TBD',
  research: 'R&D',
  development: 'Dev',
  testing: 'Test',
  delivered: 'Done',
  retired: 'Off',
}
function progressText(n) {
  const ratio = n.progress
  return ratio ? ratio.complete + '/' + ratio.total : ''
}

const expanded = ref(openBranches(initial, null))
const allNodes = milestones.map((item) => ({
  ...item,
  lit: item.state === 'delivered',
  progress: stageProgress(item),
}))
const byId = Object.fromEntries(allNodes.map((node) => [node.id, node]))
const visible = computed(() => visibleNodes(allNodes, expanded.value))
const geometry = computed(() => treeLayout(visible.value))
const nodes = computed(() =>
  visible.value.map((item) => ({
    ...item,
    ...geometry.value.positions.get(item.id),
  })),
)
const links = computed(() => {
  const shown = new Map(nodes.value.map((n) => [n.id, n]))
  return nodes.value.flatMap((target) =>
    target.from.map((id) => {
      const source = shown.get(id)
      return {
        source,
        target,
        lit: (source.lit || source.category) && target.lit,
        path: branch(source, target, flow.value),
      }
    }),
  )
})
const summary = computed(() => overview(visible.value))
const root = computed(() => geometry.value.positions.get(initial)[flow.value])
const active = computed(() => byId[selection.value])
const test = computed(() => active.value.tests?.find((t) => t.id === testId.value) ?? active.value.tests?.[0])
const successors = computed(() => allNodes.filter((n) => n.from.includes(selection.value)))
const categoryLabel = ['分支', 'Branch']
const connections = computed(() => {
  const { id, from, requires = [] } = active.value
  const isParent = (key) => key === initial || expandable.has(key)
  const parent = from.filter(isParent)
  const before = [...from.filter((key) => !isParent(key)), ...requires]
  return [
    [tr('所属分支', 'Parent'), parent.map((key) => byId[key])],
    [tr('前置', 'Before'), before.map((key) => byId[key])],
    [isParent(id) ? tr('下级', 'Branches') : tr('后续', 'After'), successors.value],
  ].filter(([, group]) => group.length)
})
const verified = (item) =>
  item.hardware ? tr('真机已验证', 'Hardware verified') : tr('本地已验证', 'Locally verified')
const branchSize = (id) => allNodes.filter((n) => n.from.includes(id)).length
const stage = (n) => (n.category ? pick(categoryLabel) : pick(states[n.state]))
const toggleText = (id) =>
  expanded.value.has(id) ? tr('收起分支', 'Collapse branch') : tr('展开分支', 'Expand branch')
const focus = computed(() => hover.value || selection.value)
const upstream = computed(() => {
  const ids = new Set([focus.value])
  for (const id of ids) {
    for (const parent of byId[id].from) ids.add(parent)
  }
  return ids
})

function loadLayout() {
  const query = new URL(location.href).searchParams.get('layout')
  let saved
  try {
    saved = localStorage.getItem(layoutKey)
  } catch {
    // The shared link still works when storage is disabled.
  }
  layout.value = Object.hasOwn(layouts, query) ? query : Object.hasOwn(layouts, saved) ? saved : 'auto'
  updateFlow()
}

function setLayout(value) {
  layout.value = value
  const url = new URL(location.href)
  if (value === 'auto') url.searchParams.delete('layout')
  else url.searchParams.set('layout', value)
  history.replaceState(history.state, '', url)
  try {
    if (value === 'auto') localStorage.removeItem(layoutKey)
    else localStorage.setItem(layoutKey, value)
  } catch {
    // Current tab and URL keep the choice even without local storage.
  }
  updateFlow()
}

function updateFlow() {
  hover.value = ''
  flow.value = treeFlow(layout.value, window.innerWidth, window.innerHeight)
  reveal()
}

function resizeTree() {
  cancelAnimationFrame(resizeFrame)
  resizeFrame = requestAnimationFrame(updateFlow)
}

async function reveal(resetDetails = false) {
  await nextTick()
  const panel = tree.value
  const node = panel?.querySelector('[aria-pressed="true"]')
  if (!node) return
  if (resetDetails && inspector.value) inspector.value.scrollTop = 0
  const box = panel.getBoundingClientRect()
  const bounds = [node, node.querySelector('strong'), node.querySelector('.node-stage')].map((el) =>
    el.getBoundingClientRect(),
  )
  // Include the first new tier when opening a subtree at the viewport edge.
  if (expanded.value.has(selection.value)) {
    for (const child of successors.value) {
      const el = panel.querySelector('[data-node="' + child.id + '"] strong')
      if (!el) continue
      const r = el.getBoundingClientRect()
      if (
        r.bottom - bounds[0].top < panel.clientHeight - 18 &&
        r.right - bounds[0].left < panel.clientWidth - 18
      )
        bounds.push(r)
    }
  }
  const left = Math.min(...bounds.map((r) => r.left)) - box.left
  const right = Math.max(...bounds.map((r) => r.right)) - box.left
  const top = Math.min(...bounds.map((r) => r.top)) - box.top
  const bottom = Math.max(...bounds.map((r) => r.bottom)) - box.top
  if (right > panel.clientWidth - 8) panel.scrollLeft += right - panel.clientWidth + 8
  else if (left < 8) panel.scrollLeft += left - 8
  if (bottom > panel.clientHeight - 8) panel.scrollTop += bottom - panel.clientHeight + 8
  else if (top < 8) panel.scrollTop += top - 8
}

function readHash() {
  let key
  try {
    key = decodeURIComponent(location.hash.slice(1))
  } catch {
    key = ''
  }
  const legacy = {
    用户数据怎么从框架抽离: 'memory',
    真机及正式发布验收: 'delivery-paths',
    下一步验收: 'mobile',
    一次调用如何经过框架: 'spinal',
    milestones: 'delivery-paths',
    'physical-and-production-release-acceptance': 'delivery-paths',
    'what-belongs-to-the-user': 'memory',
  }
  const [id, choice] = key.split('--')
  hover.value = ''
  selection.value = Object.hasOwn(byId, id) ? id : Object.hasOwn(legacy, key) ? legacy[key] : initial
  expanded.value = openBranches(
    selection.value,
    new URL(location.href).searchParams.get('open'),
    compactDefault,
  )
  if (active.value.state !== spotlight.value) spotlight.value = ''
  testId.value = choice || ''
  folded.value = !Object.hasOwn(byId, id) || (expandable.has(id) && !choice)
  reveal(true)
}

function choose(id, { choice = '', toggle = false, keepFold = false } = {}) {
  let open = new Set(expanded.value)
  if (toggle && expandable.has(id) && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const panel = tree.value
    panel.classList.add('reflow')
    clearTimeout(reflowTimer)
    reflowTimer = setTimeout(() => {
      panel.classList.remove('reflow')
      reveal()
    }, 270)
  }
  if (expandable.has(id) && !choice && !keepFold) {
    if (toggle) open = toggleBranch(open, id)
    else open.add(id)
  }
  // Keep simple links short. Encode other open branches for reload and Back.
  const defaults = openBranches(id, null, compactDefault)
  const url = new URL(location.href)
  if (open.size === defaults.size && [...open].every((key) => defaults.has(key)))
    url.searchParams.delete('open')
  else url.searchParams.set('open', [...open].join(',') || 'none')
  url.hash = id + (choice ? '--' + choice : '')
  if (location.href !== url.href) history.pushState(history.state, '', url)
  readHash()
}

function restoreView() {
  loadLayout()
  readHash()
}

function toggleDetail() {
  folded.value = !folded.value
  reveal()
}

function highlight(state) {
  if (spotlight.value === state) {
    spotlight.value = ''
    return
  }
  if (active.value.state !== state)
    choose(visible.value.find((n) => n.state === state).id, { keepFold: true })
  spotlight.value = state
  folded.value = true
  reveal()
}

onMounted(() => {
  restoreView()
  // Open on the full tree on small screens. A linked check goes straight to its evidence.
  if (!testId.value) folded.value = true
  window.addEventListener('hashchange', readHash)
  window.addEventListener('popstate', restoreView)
  window.addEventListener('resize', resizeTree)
})
onUnmounted(() => {
  window.removeEventListener('hashchange', readHash)
  window.removeEventListener('popstate', restoreView)
  window.removeEventListener('resize', resizeTree)
  clearTimeout(reflowTimer)
  cancelAnimationFrame(resizeFrame)
})
</script>

<template>
  <main class="roadmap" :data-flow="flow" :lang="tr('zh-CN', 'en')">
    <svg aria-hidden="true" class="space" width="100%" height="100%">
      <defs>
        <pattern id="map-stars" width="761" height="617" patternUnits="userSpaceOnUse">
          <circle
            v-for="i in 230"
            :key="i"
            :cx="(i ** 3 * 47) % 761"
            :cy="(i * i * 19 + i * 41) % 617"
            :r="i % 23 === 0 ? 1.28 : 0.65"
            :opacity="0.16 + (i % 10) * 0.054"
          />
          <path
            v-for="i in 7"
            :key="'x' + i"
            :transform="`translate(${(i * 153) % 761},${(i * i * 111) % 617})`"
            d="M-4 0H4 M0-4V4"
            stroke="currentColor"
            opacity=".45"
            stroke-width=".8"
          />
        </pattern>
      </defs>
      <rect width="100%" height="100%" fill="url(#map-stars)" />
    </svg>
    <div class="contents">
      <header class="head">
        <h1>{{ tr('脊髓科技树', 'Spinal tech tree') }}</h1>
        <div class="layout-switch" role="group" :aria-label="tr('科技树布局', 'Tree layout')">
          <button
            type="button"
            v-for="(label, mode) in layouts"
            :key="mode"
            :data-layout="mode"
            :aria-pressed="mode === layout"
            :aria-label="pick(label)"
            :title="pick(label)"
            @click="setLayout(mode)"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path v-if="mode === 'auto'" d="M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5M8 12l4-4 4 4-4 4z" />
              <g v-else :transform="mode === 'horizontal' ? 'rotate(-90 12 12)' : undefined">
                <path d="M12 7v5M5 17v-5h14v5" />
                <circle cx="12" cy="5" r="2.5" />
                <circle cx="5" cy="19" r="2.5" />
                <circle cx="19" cy="19" r="2.5" />
              </g>
            </svg>
            <span>{{ pick(label) }}</span>
          </button>
        </div>
        <div
          class="stages"
          role="group"
          :aria-label="tr('按阶段突出显示，再点一次恢复全图', 'Highlight a stage. Select again to reset.')"
        >
          <button
            v-for="(label, state) in states"
            type="button"
            :key="state"
            :data-stage="state"
            :aria-pressed="spotlight === state"
            :disabled="!summary.counts[state]"
            :title="
              spotlight === state
                ? tr('恢复全图', 'Show all')
                : tr('突出显示', 'Highlight') + ' · ' + pick(label)
            "
            @click="highlight(state)"
          >
            <span>{{ pick(label) }}</span
            ><b>{{ summary.counts[state] }}</b>
          </button>
        </div>
        <div
          class="progress"
          :title="tr('统计图中已展开的里程碑，分类不计入', 'Visible milestones only, excluding categories')"
        >
          <span class="ticks" aria-hidden="true">
            <i v-for="i in summary.total" :key="i" :class="{ lit: i <= summary.lit }"></i>
          </span>
          <span>{{ tr('已点亮', 'Lit') }}</span>
          <b>{{ summary.lit }}</b
          ><span>/ {{ summary.total }}</span>
        </div>
      </header>

      <section
        ref="tree"
        class="chart"
        :aria-label="
          tr('从脊髓 MCP 展开的能力与验证顺序', 'Capabilities and trials branching from Spinal MCP')
        "
      >
        <div class="graph" :style="{ '--tiers': geometry.rows, '--compact': geometry.compactRows }">
          <svg
            class="radar"
            :style="{ left: root[0] / 10 + '%', top: root[1] / 10 + '%' }"
            aria-hidden="true"
            viewBox="-200 -200 400 400"
            fill="none"
            stroke="currentColor"
          >
            <circle r="192" stroke-dasharray="1 9.053" stroke-width="3" />
            <circle r="167" stroke-dasharray="64 12 2 12 8 12 8 12 2 12 105 13" />
            <circle r="134" />
            <circle r="100" stroke-dasharray=".85 6.29" stroke-width="2" />
            <path d="M0 -174v14M0 174v-14M-174 0h14M174 0h-14M-9 -134h18M-9 134h18" stroke-width="2" />
          </svg>
          <svg aria-hidden="true" class="routes" viewBox="0 0 1000 1000" preserveAspectRatio="none">
            <g
              v-for="edge in links"
              :key="edge.source.id + ':' + edge.target.id"
              :class="{ lit: edge.lit }"
              :data-dim="!!spotlight && (edge.source.state !== spotlight || edge.target.state !== spotlight)"
              :data-path="upstream.has(edge.target.id) || edge.source.id === focus"
            >
              <path class="track" :d="edge.path" />
              <path class="trace" pathLength="100" :d="edge.path" />
            </g>
          </svg>

          <button
            v-for="n in nodes"
            :key="n.id"
            type="button"
            :data-node="n.id"
            :data-stage="n.state"
            :class="[
              'node',
              {
                chosen: selection === n.id,
                root: !n.from.length,
                lit: n.lit,
                category: n.category,
                expandable: expandable.has(n.id),
                leaf: n.parent && !n.category,
                dim: spotlight && n.state !== spotlight,
              },
            ]"
            :style="{
              '--x': n[flow][0] / 10 + '%',
              '--y': n[flow][1] / 10 + '%',
            }"
            :aria-label="
              [pick(n.name), stage(n), progressText(n), expandable.has(n.id) && toggleText(n.id)]
                .filter(Boolean)
                .join(' · ')
            "
            :aria-expanded="expandable.has(n.id) ? expanded.has(n.id) : undefined"
            :title="expandable.has(n.id) ? toggleText(n.id) : undefined"
            :aria-pressed="selection === n.id"
            aria-controls="milestone"
            @pointerenter="$event.pointerType === 'mouse' && (hover = n.id)"
            @pointerleave="hover = ''"
            @focus="hover = n.id"
            @blur="hover = ''"
            @click="choose(n.id, { toggle: true })"
          >
            <span class="hub">
              <svg viewBox="0 0 100 100" class="crystal" aria-hidden="true">
                <path class="shell" d="M50 3 91 26.5v47L50 97 9 73.5v-47Z" />
                <path class="inset" d="M50 11 84 30.5v39L50 89 16 69.5v-39Z" />
                <path
                  class="facets"
                  d="m34 12 16-9 16 9M9 43V26.5l14-8M77 18.5l14 8V43M9 57v16.5l14 8m68-24.5v16.5l-14 8M34 88l16 9 16-9"
                />
              </svg>
              <svg class="glyph" viewBox="0 0 24 24" aria-hidden="true"><path :d="n.icon" /></svg>
              <svg v-if="n.lit" class="done" viewBox="0 0 18 18" aria-hidden="true">
                <circle cx="9" cy="9" r="8" />
                <path d="m5.4 9 2.4 2.4 4.8-5" />
              </svg>
              <span v-if="expandable.has(n.id)" class="disclosure" aria-hidden="true"></span>
              <svg class="bracket" viewBox="0 0 100 100" aria-hidden="true">
                <path d="M13 18H5v9m82-9h8v9M5 73v9h8m74 0h8v-9" />
              </svg>
            </span>
            <span class="node-label">
              <strong>{{ pick(n.name) }}</strong>
              <small class="node-stage">
                <span v-if="n.category">{{ branchSize(n.id) }} {{ tr('项', 'items') }}</span>
                <span v-else>{{ tr(states[n.state][0], shortStage[n.state]) }}</span>
                <b v-if="n.progress">{{ progressText(n) }}</b>
              </small>
            </span>
          </button>
        </div>
      </section>

      <section
        ref="inspector"
        id="milestone"
        class="detail"
        :class="{ lit: active.lit, folded }"
        aria-live="polite"
      >
        <button type="button" class="fold" :aria-expanded="!folded" @click="toggleDetail">
          <span>{{ pick(active.name) }}</span>
          <small>{{ active.lit ? verified(active) : stage(active) }} {{ progressText(active) }}</small>
          <svg aria-hidden="true" viewBox="0 0 20 20"><path d="m4 13 6-6 6 6" /></svg>
        </button>
        <div :key="active.id" class="detail-main">
          <div class="identity">
            <small
              >{{ stage(active) }}<template v-if="active.lit"> · {{ verified(active) }}</template
              ><template v-else-if="active.state === 'testing'">
                · {{ tr('待真机验收', 'Hardware pending') }}</template
              ><template v-else-if="active.track"> · ROS 2 {{ pick(tracks[active.track]) }}</template></small
            >
            <h2>{{ pick(active.name) }}</h2>
            <span v-if="active.caption">{{ active.caption }}</span>
          </div>
          <div class="criteria">
            <div v-if="active.progress" class="stage-work">
              <span class="stage-meter">
                {{ tr('本阶段', 'This stage') }} <b>{{ progressText(active) }}</b>
                <progress
                  :aria-label="tr('本阶段进度', 'Stage progress')"
                  :value="active.progress.complete"
                  :max="active.progress.total"
                ></progress>
              </span>
              <span
                class="work-item"
                v-for="item in active.work"
                :key="item.name[1]"
                :class="{ complete: item.done }"
              >
                <svg viewBox="0 0 16 16" aria-hidden="true">
                  <circle cx="8" cy="8" r="6.5" />
                  <path v-if="item.done" d="m4.8 8 2 2.2 4.4-4.5" />
                </svg>
                <span class="sr-only">{{
                  item.done ? tr('已完成', 'Completed') : tr('待完成', 'Pending')
                }}</span
                >{{ pick(item.name) }}
              </span>
            </div>
            <div v-if="test" class="topics" role="group" :aria-label="tr('计划验证项', 'Proposed checks')">
              <button
                type="button"
                v-for="item in active.tests"
                :key="item.id"
                :aria-pressed="item.id === test.id"
                @click="choose(active.id, { choice: item.id })"
              >
                {{ pick(item.name) }}
              </button>
            </div>
            <p>{{ pick(active.evidence) }}</p>
            <p v-if="active.category">
              {{
                tr(
                  '点选带加号的节点，在原图上展开。再次点选只收起当前分支。',
                  'Select a plus to expand a branch in place. Select it again to fold only that branch.',
                )
              }}
            </p>
            <p v-else-if="active.state !== 'retired'">
              <b>{{ active.lit ? tr('通过条件', 'Pass criteria') : tr('点亮条件', 'Unlock when') }}</b
              >{{ pick(test ? test.check : active.check) }}
            </p>
          </div>
          <a v-if="test" class="open" :href="test.url" target="_blank" rel="noopener noreferrer"
            >{{ tr('官方参考', 'Upstream docs') }} <span>↗</span></a
          >
          <a v-else class="open" :href="href(pick(active.link))">{{ pick(active.action) }} <span>↗</span></a>
        </div>
        <div class="connections">
          <div class="steps" v-for="[label, group] in connections" :key="label">
            <span>{{ label }}</span>
            <button type="button" v-for="n in group" :key="n.id" @click="choose(n.id)">
              {{ pick(n.name) }}
            </button>
          </div>
          <a class="notes" :href="href('/reference/roadmap-notes')"
            >{{ tr('验收说明', 'Milestone notes') }} ↗</a
          >
        </div>
      </section>
    </div>
  </main>
</template>

<style scoped src="./roadmap.css"></style>
