<script setup>
import { ref, onMounted } from 'vue'
import { useData, withBase } from 'vitepress'
import { homeCopy } from './home-copy.js'
import { installPrompt } from '../install-prompt.mjs'
import galaxyArt from './galaxy.webp'
import abyssArt from './abyss.webp'

const { english } = defineProps({ english: Boolean })
const copy = homeCopy[english ? 'en' : 'zh']
const { theme } = useData()
const prompt = installPrompt(theme.value.installSource, english)
const abyss = ref(false)
const status = ref('')
const manual = ref(false)
const current = ref(-1)
const tr = (zh, en) => (english ? en : zh)
const link = (path) => withBase((english ? '/en' : '') + path)
const nodes = [
  [
    205,
    112,
    'Pi 大脑',
    'AI agent',
    '/guide/mobile#pi-brain',
    '/guide/quickstart',
    'M12 5C7 0 3 6 5 9C0 10 2 18 6 17C6 22 12 22 12 18V5C17 0 21 6 19 9C24 10 22 18 18 17C18 22 12 22 12 18M5 9Q9 9 8 13M19 9Q15 9 16 13',
  ],
  [
    541,
    106,
    '神经节',
    'Gateways',
    '/contribute/advanced',
    '/contribute/hardware',
    'M9 3H15V9H9ZM3 16H9V22H3ZM15 16H21V22H15ZM12 9V12H6V16M12 12H18V16',
  ],
  [
    665,
    318,
    '器官清单',
    'Hardware',
    '/guide/organs',
    '/contribute/',
    'M5 5H19V19H5ZM9 9H15V15H9ZM9 2V5M15 2V5M9 19V22M15 19V22M2 9H5M2 15H5M19 9H22M19 15H22',
  ],
  [
    542,
    533,
    '应用星系',
    'Apps',
    '/apps/',
    '/apps/',
    'M4 4H10V10H4ZM14 4H20V10H14ZM4 14H10V20H4ZM14 14H20V20H14Z',
  ],
  [
    207,
    535,
    '开发指南',
    'Build',
    '/contribute/',
    '/contribute/elf',
    'M7 6L1 12L7 18M17 6L23 12L17 18M15 3L9 21',
  ],
  [
    91,
    318,
    '手机接入',
    'Protocols',
    '/guide/mobile',
    '/reference/protocol',
    'M7 2H17Q19 2 19 4V20Q19 22 17 22H7Q5 22 5 20V4Q5 2 7 2ZM10 18H14',
  ],
].map(([x, y, zh, en, path, alt, icon], i) => ({
  x,
  y,
  label: tr(zh, en),
  href: withBase(english ? '/en' + alt : path),
  icon,
  d: `M380 336 Q${x * 0.45 + 209 + (i % 2 ? 40 : -40)} ${y * 0.55 + 120} ${x} ${y}`,
}))
onMounted(() => {
  abyss.value = document.documentElement.classList.contains('abyss')
  try {
    abyss.value = localStorage.getItem('spinal.skin') === 'abyss'
  } catch {}
})
function switchTheme(next) {
  abyss.value = next
  document.documentElement.classList.toggle('abyss', next)
  try {
    localStorage.setItem('spinal.skin', next ? 'abyss' : 'orbit')
  } catch {}
}
async function copyPrompt() {
  try {
    await navigator.clipboard.writeText(prompt)
    status.value = copy.copied + ' · ' + tr('粘贴给你的 AI 助手即可', 'Paste it into your AI assistant')
    manual.value = false
  } catch {
    manual.value = true
    status.value = copy.copyError
  }
}
</script>

<template>
  <main class="nexus" :class="{ deep: abyss }">
    <svg class="starfield" width="100%" height="100%" aria-hidden="true">
      <defs>
        <pattern id="dust" width="647" height="499" patternUnits="userSpaceOnUse">
          <circle
            v-for="i in 148"
            :key="i"
            :cx="(i ** 3 * 47) % 647"
            :cy="(i * i * 19 + 41 * i) % 499"
            :r="i % 17 === 0 ? 1.4 : 0.65"
            :opacity="0.18 + (i % 9) / 14"
          />
        </pattern>
      </defs>
      <rect width="100%" height="100%" fill="url(#dust)" />
    </svg>
    <div class="nexus-layout">
      <section class="intro">
        <div class="index-label"><i /> {{ tr('脊髓文档', 'Documentation') }} <span>/</span> NEURAL ATLAS</div>
        <h1>Spinal<span>.</span></h1>
        <h2>{{ tr('让 AI 用上真实设备', 'Connect AI to real devices') }}</h2>
        <p>
          {{
            tr(
              '用一句话，让 AI 调用相机、屏幕和扬声器。你也可以在手机上开发应用，直接装到设备里。',
              'Ask AI to use a camera, screen or speaker. Build an app on your phone and install it directly on your device.',
            )
          }}
        </p>
        <div class="launch">
          <a :href="withBase('/START.html') + tr('?lang=zh', '?lang=en')" target="_blank" rel="noopener"
            >{{ tr('试玩虚拟屏', 'Try the demo') }}
            <svg viewBox="0 0 24 24"><path d="M3 12H21M14 5L21 12L14 19" /></svg
          ></a>
          <button @click="copyPrompt">
            <svg viewBox="0 0 24 24">
              <rect x="8" y="8" width="13" height="13" rx="2" />
              <path d="M5 16H3V3H16V5" /></svg
            >{{ copy.copyButton }}
          </button>
        </div>
        <div class="notice" role="status">{{ status }}</div>
        <textarea
          v-if="manual"
          readonly
          :aria-label="copy.copyButton"
          @focus="$event.target.select()"
          :value="prompt"
        />
      </section>
      <nav class="atlas" :aria-label="tr('神经地图', 'Neural atlas')">
        <svg class="orbits" viewBox="0 0 760 680" aria-hidden="true">
          <g transform="translate(380 318)" fill="none" stroke="currentColor">
            <circle r="209" opacity=".13" />
            <circle r="218" stroke-dasharray="1 7" opacity=".48" />
            <ellipse rx="285" ry="267" opacity=".31" />
            <ellipse rx="298" ry="279" stroke-dasharray="3 9" opacity=".28" />
            <ellipse rx="361" ry="204" transform="rotate(-30)" opacity=".18" />
            <ellipse rx="353" ry="187" transform="rotate(32)" opacity=".13" />
            <g class="orbit-spin">
              <circle cx="209" r="4" fill="currentColor" />
              <circle cx="-209" r="3" fill="currentColor" />
            </g>
          </g>
          <g v-for="(n, i) in nodes" :key="i" :class="{ lit: current === i }">
            <path :d="n.d" fill="none" class="axon" />
            <circle class="impulse" r="3">
              <animateMotion
                :path="n.d"
                :begin="-i * 0.72 + 's'"
                dur="5s"
                keyPoints="0;1;1;0;0"
                keyTimes="0;.35;.44;.8;1"
                calcMode="linear"
                repeatCount="indefinite"
              />
            </circle>
          </g>
        </svg>
        <img :src="abyss ? abyssArt : galaxyArt" width="1520" height="1360" alt="" fetchpriority="high" />
        <a
          class="atlas-core"
          :href="link('/reference/architecture')"
          :aria-label="tr('脊髓 MCP · 框架架构', 'MCP architecture')"
          ><span>{{ tr('脊髓 MCP', 'Spinal MCP') }} ↗</span></a
        >
        <a
          v-for="(n, i) in nodes"
          :key="n.label"
          class="satellite"
          :style="{ left: n.x / 7.6 + '%', top: n.y / 6.8 + '%' }"
          :href="n.href"
          @mouseenter="current = i"
          @mouseleave="current = -1"
          @focus="current = i"
          @blur="current = -1"
        >
          <span
            ><svg viewBox="0 0 24 24"><path :d="n.icon" /></svg
          ></span>
          <b>{{ n.label }}</b>
        </a>
      </nav>
    </div>
    <footer class="atlas-tools">
      <div class="skins" :aria-label="tr('地图风格', 'Map style')" role="group">
        <button :aria-pressed="!abyss" @click="switchTheme(false)">
          <svg viewBox="0 0 24 24">
            <circle cx="12" cy="12" r="7" />
            <ellipse cx="12" cy="12" rx="12" ry="3" transform="rotate(-35 12 12)" /></svg
          >{{ tr('星系', 'Galaxy') }}
        </button>
        <button :aria-pressed="abyss" @click="switchTheme(true)">
          <svg viewBox="0 0 24 24">
            <path
              d="M2 12Q12 -1 22 12Q12 25 2 12ZM12 8Q8 12 12 16Q16 12 12 8M5 8L3 5M12 5V2M19 8L21 5"
            /></svg
          >{{ tr('克苏鲁', 'Abyss') }}
        </button>
      </div>
      <a :href="link('/apps/price-tag-scene')">{{ tr('观看联动演示', 'See a workflow') }} <span>↗</span></a>
    </footer>
  </main>
</template>
