<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { withBase } from 'vitepress'

const { english } = defineProps({ english: Boolean })
const t = (zh, en) => english ? en : zh
const lang = t('zh', 'en')
const url = withBase('/START.html') + '?lang=' + lang
const guide = {
  note: [
    'XIAO Cam + ' + t('扬声器', 'speaker'),
    t('也可以用电脑的摄像头和扬声器。拍一张新便签，核对图片和声音。', 'A computer camera and speaker also work. Use a fresh note and check both the photo and sound.'),
    '/guide/organs',
  ],
  agenda: [
    'EE05 · 800 × 480',
    t('用自己提供的日程生成黑白画面。读回刷新状态，再核对实屏。', 'Provide a schedule, draw a monochrome image and compare the refresh receipt with the screen.'),
    '/guide/organs',
  ],
  pet: [
    'LCD147 · IMU + LCD',
    t('让助手在连接的屏幕上预览表情，再用真实倾角切换。', 'Ask the assistant to preview a face on a connected display, then change it with a real tilt.'),
    '/guide/mobile#panel',
  ],
  price: [
    'XIAO Cam + EE05 + LCD147',
    t('完整联动还需要语音合成、扬声器和远端主机。先核对商品和唯一价格，再更新两块屏。', 'For the full workflow add speech, a speaker and a remote host. Match a unique price before updating both displays.'),
    '/apps/price-tag-scene',
  ],
}
const selected = ref('note')
const step = ref(0)
const height = ref(624)
const player = ref()
const active = computed(() => guide[selected.value])
let size, selection
function disconnect() {
  size?.disconnect()
  selection?.disconnect()
}
function observe() {
  disconnect()
  const doc = player.value?.contentDocument
  const section = doc?.getElementById('stories')
  if (!section) return
  function update() {
    if (Object.hasOwn(guide, section.dataset.active)) selected.value = section.dataset.active
    step.value = Number(section.dataset.step) || 0
  }
  selection = new MutationObserver(update)
  selection.observe(section, { attributes: true, attributeFilter: ['data-active', 'data-step'] })
  size = new ResizeObserver(() => { height.value = Math.ceil(doc.body.getBoundingClientRect().height) + 1 })
  size.observe(doc.body)
  update()
}
// The frame may finish loading before the static page hydrates.
onMounted(observe)
onUnmounted(disconnect)
</script>

<template>
  <div class="scene-guide">
    <iframe
      ref="player"
      :src="url + '&scene=note&embed=1'"
      :title="t('四个可互动的虚拟场景','Four interactive, simulated examples')"
      :style="{ height: height + 'px' }"
      @load="observe"
    />
    <div class="scene-next" aria-live="polite">
      <b>{{ t('接实物','Hardware') }} · {{ active[0] }}</b>
      <span>{{ active[1] }}</span>
      <div>
        <a :href="withBase((english ? '/en' : '') + active[2])">{{ t('查看接线','Connections') }} →</a>
        <a :href="url + '&scene=' + selected + '&step=' + step" target="_blank" rel="noopener">{{ t('单独打开','Full screen') }} ↗</a>
      </div>
    </div>
  </div>
</template>

<style scoped>
.scene-guide {background:#081b20;color:#e9feef;border:1px solid #41615e;border-radius:20px;overflow:hidden;margin:22px 0}
.scene-guide iframe {width:100%;display:block;border:0}
.scene-next {padding:16px 6%;border-top:1px solid #305051;display:grid;gap:6px;font-size:14px;line-height:1.6}
.scene-next b {color:#ffd795}
.scene-next a {color:#a7f7d0;margin-right:1.25em;text-decoration:none;font-weight:650}
.scene-next a:hover {text-decoration:underline}
</style>
