<script setup>
import { ref } from 'vue'
defineProps({ steps: { type: Array, required: true }, selectable: Boolean })
const chosen = ref(0)
const icons = {
  pc: 'M5 7H43V33H5Z M24 33V40M13 40H35',
  cloud: 'M13 36a9 9 0 0 1-1-18a13 13 0 0 1 25 2a8 8 0 0 1-1 16Z M19 24l5-5 5 5M24 19v12',
  lock: 'M11 20H37V41H11Z M16 20V14a8 8 0 0 1 16 0v6 M24 28V34',
  phone: 'M17 4H31Q36 4 36 9V39Q36 44 31 44H17Q12 44 12 39V9Q12 4 17 4Z M21 38H27',
  screen: 'M4 9H44V39H4Z M10 31L20 20L27 27L32 22L39 31Z M31 15h2',
  lcd: 'M14 4H34V44H14Z M19 25L22 25L25 17L28 30L30 25M22 39h4',
  cam: 'M4 15H14L18 9H30L34 15H44V39H4Z M32 26a8 8 0 1 1-16 0a8 8 0 0 1 16 0M37 20h1',
  sound: 'M6 18H14L24 9V39L14 30H6Z M31 16Q39 24 31 32 M36 10Q50 24 36 38',
  chip: 'M10 10H38V38H10Z M17 17H31V31H17Z M17 4V10M31 4V10M17 38V44M31 38V44M4 17H10M4 31H10M38 17H44M38 31H44',
  net: 'M24 4L42 14V34L24 44L6 34V14Z M6 14L24 24L42 14M24 24V44',
  check: 'M41 24a17 17 0 1 1-34 0a17 17 0 1 1 34 0M15 24L21 30L33 17',
  wave: 'M4 18Q24 -1 44 18M10 25Q24 12 38 25M16 32Q24 24 32 32M23 39H25',
  usb: 'M24 43V5M18 11L24 5L30 11M24 33L11 24V16M24 30L37 20V14M9 16H13M35 14H39',
  app: 'M6 6H20V20H6Z M28 6H42V20H28Z M6 28H20V42H6Z M28 35H42M35 28V42',
  brain:
    'M24 11C21 2 10 5 11 14C2 14 2 27 8 29C4 37 19 47 24 37C29 47 44 37 40 29C46 27 46 14 37 14C38 5 27 2 24 11V37 M11 14Q13 19 17 19M37 14Q35 19 31 19M8 29Q16 26 17 32M40 29Q32 26 31 32',
}
</script>
<template>
  <div class="sketch">
    <div class="track" :class="{ flow: !selectable }">
      <component
        v-for="([icon, label, note], i) in steps"
        :key="label"
        :is="selectable ? 'button' : 'div'"
        :aria-pressed="selectable ? chosen === i : undefined"
        @click="selectable && (chosen = i)"
      >
        <svg
          viewBox="0 0 48 48"
          fill="none"
          stroke="currentColor"
          stroke-width="2.4"
          stroke-linejoin="round"
          stroke-linecap="round"
          aria-hidden="true"
        >
          <path :d="icons[icon]" />
        </svg>
        <b>{{ label }}</b
        ><span>{{ note }}</span>
      </component>
    </div>
    <div v-if="selectable" class="answer" aria-live="polite">{{ steps[chosen][3] }}</div>
  </div>
</template>
<style scoped>
.sketch {
  margin: 18px 0;
  background: radial-gradient(ellipse at top, color-mix(in srgb, var(--ion) 9%, var(--bed)), var(--night));
  color: var(--ion);
  border-radius: 16px;
  padding: 20px 1% 16px;
}
.track {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  text-align: center;
}
.track > * {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  font-size: 14px;
  line-height: 1.6;
}
.track svg {
  width: 58px;
  padding: 10px;
  border: 1px solid;
  border-radius: 50%;
  margin-bottom: 10px;
  box-shadow: 0 0 18px color-mix(in srgb, currentColor 15%, transparent);
}
.track b {
  color: #f2f6ff;
}
.track span {
  font-size: 12px;
}
.track button:is(:hover, [aria-pressed='true']) svg {
  background: var(--ion);
  color: var(--night);
  box-shadow: 0 0 18px color-mix(in srgb, var(--ion) 45%, transparent);
}
.track button[aria-pressed='false'] {
  color: #9daec3;
}
.flow > :nth-child(2) {
  color: var(--halo);
}
.flow > :not(:last-child):after {
  content: '';
  position: absolute;
  top: 24px;
  left: calc(50% + 32px);
  width: calc(100% - 64px);
  height: 10px;
  background: currentColor;
  clip-path: polygon(
    0 44%,
    calc(100% - 6px) 44%,
    calc(100% - 6px) 0,
    100% 50%,
    calc(100% - 6px) 100%,
    calc(100% - 6px) 56%,
    0 56%
  );
}
.answer {
  border-top: 1px solid #ffffff25;
  padding: 12px 0 0;
  margin: 14px 4% 0;
  color: #e1ebff;
  font-size: 15px;
}
</style>
