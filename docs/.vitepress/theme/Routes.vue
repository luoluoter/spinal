<script setup>
import { ref } from 'vue'
import { withBase } from 'vitepress'
defineProps({ start: Boolean })
const active = ref(0)
const paths = {
  pc: 'M4 6H36V28H4Z M20 28V34M11 34H29',
  phone: 'M13 3H27Q30 3 30 6V34Q30 37 27 37H13Q10 37 10 34V6Q10 3 13 3M18 32H22',
  chip: 'M8 8H32V32H8Z M15 15H25V25H15Z M15 3V8M25 3V8M15 32V37M25 32V37M3 15H8M3 25H8M32 15H37M32 25H37',
  mcp: 'M20 3L35 12V28L20 37L5 28V12Z M5 12L20 21L35 12M20 21V37',
  usb: 'M20 36V4M15 9L20 4L25 9M20 29L9 21V14M20 25L31 17V12M7 14H11M29 12H33',
}
const entries = [
  ['pc', '用电脑', '安装脊髓', '#install-and-discover'],
  ['phone', '用手机', '接入器官', '/guide/mobile'],
  ['chip', '查设备', '器官清单', '/guide/organs'],
]
const routes = [
  [
    '电脑调用',
    [
      ['pc', '电脑 Agent', 'Skill'],
      ['mcp', '脊髓 MCP', '适配器 / 神经节'],
      ['chip', '相机', '返回照片'],
    ],
    '脊髓按器官身份选择连接。核对相机 ID 和回执，再打开新拍的照片。',
  ],
  [
    '手机直连',
    [
      ['phone', '手机', '星系 / Pi'],
      ['usb', 'USB', '安卓会话'],
      ['chip', '本地器官', '读回状态'],
    ],
    '发送前核对连接和启动标识，完成后读回设备状态。USB 控制可在本地完成。',
  ],
  [
    '手机远程',
    [
      ['phone', 'Pi 大脑', 'HTTPS'],
      ['mcp', '脊髓 MCP', '能力路由'],
      ['chip', '远端器官', '返回结果'],
    ],
    '先配置受保护的 MCP 地址。核对能力或应用兼容性，确认后调用并检查结果。',
  ],
]
</script>
<template>
  <div class="route-map">
    <div v-if="!start" class="choices">
      <button v-for="([name], i) in routes" :key="name" :aria-pressed="i === active" @click="active = i">
        {{ name }}
      </button>
    </div>
    <div class="orbit" :class="{ linked: !start }" :key="active" aria-live="polite">
      <component
        v-for="[icon, name, desc, url] in start ? entries : routes[active][1]"
        :is="start ? 'a' : 'div'"
        :key="name"
        :href="start ? (url.startsWith('#') ? url : withBase(url)) : undefined"
        class="node"
      >
        <svg
          viewBox="0 0 40 40"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linejoin="round"
          stroke-linecap="round"
          aria-hidden="true"
        >
          <path :d="paths[icon]" />
        </svg>
        <strong>{{ name }}</strong>
        <span>{{ desc }}{{ start ? ' ↗' : '' }}</span>
      </component>
    </div>
    <div v-if="!start" aria-live="polite">{{ routes[active][2] }}</div>
  </div>
</template>
<style scoped>
.route-map {
  background: radial-gradient(ellipse at center, var(--bed), var(--night));
  border-radius: 14px;
  padding: 14px 2%;
  color: #c0d1e4;
  font-size: 14px;
}
.choices,
.orbit {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  text-align: center;
}
.choices button {
  padding: 7px 0;
  border-bottom: 1px solid #ffffff28;
}
.choices [aria-pressed='true'] {
  color: var(--ion);
  border-color: currentColor;
}
.orbit {
  margin: 22px auto 10px;
}
.node {
  position: relative;
  display: grid;
  justify-items: center;
  color: var(--ion);
  text-decoration: none;
}
.node:nth-child(2) {
  color: var(--halo);
}
.node svg {
  width: 62px;
  border-radius: 50%;
  padding: 13px;
  background: var(--bed);
  border: 1px solid;
  box-shadow: 0 0 18px color-mix(in srgb, currentColor 22%, transparent);
  margin-bottom: 10px;
}
.node strong {
  color: white;
}
.node span {
  font-size: 12px;
}
a.node:is(:hover, :focus-visible) svg {
  box-shadow: 0 0 18px currentColor;
}
.linked .node:not(:last-child):after {
  content: '';
  position: absolute;
  top: 30px;
  left: calc(50% + 31px);
  width: calc(100% - 62px);
  height: 2px;
  background: linear-gradient(90deg, #fff3 35%, currentColor 50%, #fff3 65%) 50% / 300% 100%;
}
@media (prefers-reduced-motion: no-preference) {
  .linked .node:after {
    animation: flow 2.4s linear infinite;
  }
  .linked .node:nth-child(2):after {
    animation-delay: -1.8s;
  }
  @keyframes flow {
    0%,
    100% {
      background-position: 100%;
    }
    25%,
    50% {
      background-position: 0%;
    }
    75% {
      background-position: 100%;
    }
  }
}
</style>
