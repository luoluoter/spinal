<script setup>
import { useData, withBase } from 'vitepress'

const { english } = defineProps({ english: Boolean })
const { theme } = useData()
const tr = (zh, en) => english ? en : zh
const options = [
  ['Android', 'Spinal-Android-arm64.apk', 'ARM64 · APK', 'M8 2h8a2 2 0 0 1 2 2V20a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2M10 18h4'],
  ['macOS', 'Spinal-macOS-universal.dmg', 'Universal · DMG', 'M2 4h20v13H2ZM12 17v4M7 21h10'],
  [tr('源码', 'Source'), 'Spinal-source.zip', tr('无历史 · ZIP', 'Clean ZIP'), 'M8 6l-6 6 6 6m8-12 6 6-6 6M14 3l-4 18'],
]
</script>

<template>
  <section class="downloads">
    <template v-if="theme.release">
      <small>SPINAL　/　{{ theme.release.tag }}</small>
      <div class="destinations">
        <a v-for="[platform, asset, description, glyph] of options" :key="asset"
           :href="theme.release.assets + asset" :data-file="asset">
          <i><svg viewBox="0 0 24 24" aria-hidden="true"><path :d="glyph"/></svg></i>
          <strong>{{ platform }} ↓</strong><span>{{ description }}</span>
        </a>
      </div>
      <div class="refs">
        <a :href="theme.release.page">{{ tr('发布说明', 'Release notes') }} ↗</a>
        <a :href="theme.release.assets + 'SHA256SUMS'">SHA256SUMS ↗</a>
        <a :href="withBase('/downloads/Spinal-60s.mp4')">{{ tr('一分钟演示', '60s tour') }} ↗</a>
      </div>
    </template>
    <template v-else>
      <small>{{ tr('本站没有配置下载源', 'No downloads configured for this site') }}</small>
      <a :href="withBase('/START.html') + tr('?lang=zh','?lang=en')">{{ tr('打开离线演示', 'Play the offline demo') }} ↗</a>
    </template>
  </section>
</template>

<style scoped>
.downloads {margin:20px 0 24px;padding:24px 12px 18px;color:#c0d3e1;border:1px solid #2a4759;border-radius:22px;text-align:center;background:radial-gradient(ellipse at 50% 45%,#153848,#081426 72%)}
.downloads small {display:block;font:600 12px/1.4 ui-monospace,monospace;letter-spacing:2px;color:var(--ion)}
.downloads a {text-decoration:none;font-size:13px;color:var(--ion)}
.destinations {display:flex;position:relative;justify-content:space-around;isolation:isolate;margin:30px 0 24px}
.destinations:before {content:"";position:absolute;left:14%;right:14%;top:31px;border-top:1px dashed #57818b;z-index:-1}
.destinations a {min-width:30%;display:grid;justify-items:center;line-height:1.5}
.destinations i {display:grid;place-items:center;height:62px;width:62px;border-radius:50%;color:var(--ion);background:#0c2236;border:1px solid;box-shadow:0 0 0 6px #0c2236,0 0 0 7px #376270,0 0 38px #59d8ff30}
.destinations a:hover i, .destinations a:focus-visible i {background:var(--ion);color:#091b2b}
.destinations svg {width:30px;height:30px;fill:none;stroke:currentColor;stroke-width:1.5;stroke-linecap:round;stroke-linejoin:round}
.destinations strong {font-size:17px;color:white;margin:16px 0 3px}
.destinations span {color:#b7c9de;font-size:12px}
.refs {display:flex;gap:6px 20px;justify-content:center;flex-wrap:wrap}
@media(max-width:460px){
  .downloads {padding-inline:4px}
  .destinations strong {font-size:14px}
  .destinations span {font-size:10px}
  .refs {gap:4px 10px}
  .refs a {font-size:12px}
}
</style>
