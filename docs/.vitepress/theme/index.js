import PathSketch from './PathSketch.vue'
import DefaultTheme from 'vitepress/theme'
import { h, onMounted } from 'vue'
import './site.css'
import './nexus.css'

export default {
  extends: DefaultTheme,
  enhanceApp({ app }) {
    app.component('PathSketch', PathSketch)
  },
  Layout: {
    setup() {
      onMounted(() => {
        try {
          document.documentElement.classList.toggle('abyss', localStorage.getItem('spinal.skin') === 'abyss')
        } catch {}
      })
      return () =>
        h(DefaultTheme.Layout, null, {
          'nav-bar-title-before': () =>
            h(
              'svg',
              {
                viewBox: '0 0 32 32',
                width: 30,
                height: 30,
                class: 'spinal-mark',
                'aria-hidden': true,
              },
              [
                h('path', {
                  d: 'M16 2 29 9v14l-13 7L3 23V9Z M16 2v28M3 9l13 7 13-7M3 23l13-7 13 7',
                  fill: 'none',
                  stroke: 'currentColor',
                  'stroke-width': 1.4,
                }),
                ...[
                  [16, 16],
                  [16, 3],
                  [16, 29],
                  [3, 9],
                  [29, 9],
                  [3, 23],
                  [29, 23],
                ].map(([cx, cy], i) => h('circle', { cx, cy, r: i ? 2 : 4, fill: 'currentColor' })),
              ],
            ),
        })
    },
  },
}
