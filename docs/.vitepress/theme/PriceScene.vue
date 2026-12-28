<script setup>
import { ref } from 'vue'
import zhTag from '../../assets/price-tag/zh-ee05.png'
import zhScreen from '../../assets/price-tag/zh-lcd147.png'
import enTag from '../../assets/price-tag/en-ee05.png'
import enScreen from '../../assets/price-tag/en-lcd147.png'
defineProps({ english: Boolean })
const iced = ref(true)
</script>

<template>
  <div class="scene">
    <div class="bar">
      <span>{{ english ? 'Simulation' : '换货模拟' }}</span>
      <button
        v-for="(drink, i) in english ? ['Latte', 'Iced Americano'] : ['拿铁', '冰美式']"
        :key="drink"
        :aria-pressed="iced === !!i"
        @click="iced = !!i"
      >
        {{ drink }}
      </button>
    </div>
    <strong aria-live="polite">{{
      iced
        ? (english ? 'Iced Americano' : '冰美式') + ' · ¥15.90'
        : (english ? 'Latte' : '拿铁') + ' · ¥18.00'
    }}</strong>
    <div class="bench" aria-live="polite">
      <svg viewBox="0 0 220 260" aria-hidden="true">
        <defs>
          <linearGradient id="brew" x2=".2" y2="1">
            <stop stop-color="#ffc070" />
            <stop offset=".5" stop-color="#aa5025" />
            <stop offset="1" stop-color="#351927" />
          </linearGradient>
          <linearGradient id="glass">
            <stop stop-color="white" stop-opacity=".6" />
            <stop offset=".28" stop-color="white" stop-opacity=".05" />
            <stop offset=".82" stop-color="#143054" stop-opacity=".25" />
            <stop offset="1" stop-color="#efffff" stop-opacity=".8" />
          </linearGradient>
        </defs>
        <g fill="none" stroke="currentColor">
          <path stroke-width="2" d="M10 60V30H40 M180 30H210V60 M210 200V230H180 M40 230H10V200" />
          <ellipse cx="110" cy="206" rx="85" ry="20" opacity=".3" />
          <ellipse cx="110" cy="206" rx="68" ry="14" opacity=".5" />
        </g>
        <g v-if="iced">
          <path fill="url(#brew)" d="M52 95H168L154 199Q110 218 66 199Z" />
          <ellipse cx="110" cy="95" rx="58" ry="14" fill="#f8aa50" />
          <path d="M158 14L108 146" stroke="#8de5d7" stroke-width="9" />
          <g fill="#ffedd9" fill-opacity=".62" stroke="white">
            <rect
              v-for="(pos, i) in ['65 76', '119 79', '92 104', '130 112', '68 132']"
              :key="pos"
              :transform="'translate(' + pos + ') rotate(' + (i % 2 ? 21 : -16) + ' 14 14)'"
              width="29"
              height="28"
              rx="7"
            />
          </g>
          <path
            fill="url(#glass)"
            stroke="#cefbff"
            stroke-width="2"
            d="M48 68L64 202Q110 222 156 202L172 68Z"
          />
          <ellipse cx="110" cy="68" rx="62" ry="13" fill="#ffffff18" stroke="#cefbff" stroke-width="2" />
          <path d="M62 89L72 180" stroke="#fff9" stroke-width="4" />
        </g>
        <g v-else>
          <path
            d="M80 86q-16 -16 0 -32t0 -31 M115 86q-16 -16 0 -32t0 -26"
            fill="none"
            stroke="#ffffff80"
            stroke-width="4"
          />
          <circle cx="164" cy="144" r="27" stroke="#faf1df" stroke-width="12" fill="none" />
          <path d="M33 112Q34 210 99 210T165 112" fill="#fff6df" />
          <path d="M33 112Q34 210 99 210T165 112" fill="url(#glass)" />
          <ellipse cx="99" cy="112" rx="63" ry="22" fill="#cd8044" stroke="#fff6df" stroke-width="7" />
          <path fill="#fff6df" d="M99 126Q45 102 83 102Q94 102 99 109Q104 102 115 102Q153 102 99 126" />
        </g>
      </svg>
      <svg viewBox="0 0 100 200" fill="none" stroke="currentColor" aria-hidden="true">
        <path d="M0 100H50V28H100 M50 100V172H100" stroke-dasharray="4 4" />
        <circle cx="50" cy="100" r="25" fill="var(--bed)" />
        <path d="M35 96H41L48 90V110L41 104H35Z M54 94Q61 100 54 106 M60 90Q72 100 60 110" stroke-width="3" />
      </svg>
      <div :key="String(iced)">
        <div v-for="(label, i) in ['EE05', 'LCD147']" :key="label" class="unit">
          <div class="frame">
            <img
              v-if="iced"
              :src="(english ? [enTag, enScreen] : [zhTag, zhScreen])[i]"
              :alt="english ? 'Iced Americano ¥15.90' : '冰美式 ¥15.90'"
            />
            <div v-else class="latte">{{ english ? 'Latte' : '拿铁' }}<b>¥18.00</b></div>
          </div>
          {{ label }}
        </div>
      </div>
    </div>
    <div>
      {{
        english
          ? 'Photo → Price lookup → Voice → Tag → Remote screen'
          : '拍照查价 → 播报 → 刷新价签 → 同步远端屏幕'
      }}
    </div>
  </div>
</template>
<style scoped>
.scene {
  background: radial-gradient(
    ellipse at 25% 45%,
    color-mix(in srgb, var(--ion) 15%, var(--night)),
    var(--night) 66%
  );
  color: #dceef8;
  padding: 16px 3%;
  text-align: center;
  font-size: clamp(12px, 2vw, 14px);
  border-radius: 16px;
}
.bar {
  display: flex;
  gap: 8px;
  align-items: center;
  color: var(--ion);
}
.bar span {
  margin-right: auto;
}
.bar button {
  padding: 2px 10px;
  border: 1px solid #ffffff42;
  border-radius: 30px;
}
.bar button[aria-pressed='true'] {
  background: var(--ion);
  color: var(--night);
}
.bench {
  display: grid;
  grid-template-columns: 42% 18% 40%;
  align-items: center;
  max-width: 550px;
  margin: 14px auto 4px;
  color: var(--ion);
}
.unit {
  font: 12px/26px monospace;
  letter-spacing: 2px;
}
.frame {
  width: 91%;
  padding: 5px;
  background: #445362;
  border-radius: 7px;
  box-shadow: 0 0 16px #75dfff21;
}
.frame img {
  width: 100%;
  margin: 0;
  border-radius: 2px;
}
.unit + .unit .frame {
  background: #1b2c40;
  width: 82%;
}
.latte {
  display: grid;
  place-content: center;
  background: white;
  color: black;
  aspect-ratio: 5/3;
  letter-spacing: 0;
  line-height: 1.4;
  font-size: clamp(12px, 2vw, 16px);
}
.unit + .unit .latte {
  aspect-ratio: 320/172;
}
.latte b {
  border-top: 1px solid;
}
@media (prefers-reduced-motion: no-preference) {
  .frame {
    animation: refresh 0.45s both;
  }
  .unit + .unit .frame {
    animation-delay: 0.32s;
  }
  @keyframes refresh {
    from {
      opacity: 0.15;
      transform: translateX(-6px);
    }
  }
}
</style>
