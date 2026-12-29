import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { defineConfig } from 'vitepress'
import { configuredInstallSource, installPrompt } from './install-prompt.mjs'

const installSource = configuredInstallSource(process.env.SPINAL_INSTALL_SOURCE)
if (process.env.SPINAL_REQUIRE_INSTALL_SOURCE === '1' && !installSource) {
  throw new Error('Public docs require SPINAL_INSTALL_SOURCE to point to the published Spinal Git repository')
}

const base = process.env.DOCS_BASE || '/'
const tag = process.env.SPINAL_RELEASE_TAG
if (tag && (!/^v\d+\.\d+\.\d+$/.test(tag) || !installSource?.startsWith('https://github.com/'))) {
  throw new Error('A release needs a public GitHub repository and a stable vX.Y.Z tag')
}
const release = tag ? {
  tag,
  page: installSource.replace(/\/$/, '') + '/releases/tag/' + tag,
  assets: installSource.replace(/\/$/, '') + '/releases/download/' + tag + '/',
} : null

// Keep one offline demo in the repository, including when hosted under /<repo>/.
function demoHTML() {
  const html = readFileSync(new URL('../../START.html', import.meta.url), 'utf8')
  if (!installSource) return html
  const source = installSource.replaceAll('&', '&amp;').replaceAll('"', '&quot;').replaceAll('<', '&lt;')
  return html.replace('<head>', () => `<head><meta name="source" content="${source}">`)
}

const zhTheme = {
  siteTitle: 'SPINAL / 脊髓',
  nav: [
    { text: '快速开始', link: '/guide/quickstart' },
    { text: '下载', link: '/guide/download' },
    { text: '器官清单', link: '/guide/organs' },
    { text: '应用清单', link: '/apps/' },
    { text: '框架参考', items: [
      { text: '架构', link: '/reference/architecture' },
      { text: '协议', link: '/reference/protocol' }
    ] },
    { text: '开发指南', link: '/contribute/' },
    { text: '路线图', link: '/reference/roadmap' }
  ],
  sidebar: [
    { text: '使用脊髓', items: [
      { text: '快速开始', link: '/guide/quickstart' },
      { text: '下载和更新', link: '/guide/download' },
      { text: '场景库', link: '/guide/scenes' },
      { text: '只用手机', link: '/guide/mobile' },
      { text: '器官清单', link: '/guide/organs' },
      { text: '应用清单', link: '/apps/' },
      { text: '我的应用和官方应用', link: '/apps/ownership' },
      { text: '换货与价签同步', link: '/apps/price-tag-scene' }
    ] },
    { text: '开发指南', items: [
      { text: '从这里开始', link: '/contribute/' },
      { text: '第一次虚拟屏调用', link: '/contribute/first-signal' },
      { text: '代码索引与扩展路径', link: '/contribute/codebase' },
      { text: '进阶部署与改造', link: '/contribute/advanced' },
      { text: '接入硬件与服务', link: '/contribute/hardware' },
      { text: '开发宿主 App', link: '/contribute/host-app' },
      { text: '开发板载 ELF', link: '/contribute/elf' }
    ] },
    { text: '参考', items: [
      { text: '架构', link: '/reference/architecture' },
      { text: '版本与兼容性', link: '/reference/compatibility' },
      { text: '协议参考', link: '/reference/protocol' },
      { text: 'EE05 固件差分 OTA', link: '/reference/ee05-delta-ota' },
      { text: '发展路线图', link: '/reference/roadmap' },
      { text: '交付与验收', link: '/reference/delivery-plan' },
    ] }
  ],
  langMenuLabel: '切换语言',
  skipToContentLabel: '跳到正文',
  outline: { label: '本页内容' },
  docFooter: { prev: '上一篇', next: '下一篇' },
  returnToTopLabel: '回到顶部',
  sidebarMenuLabel: '文档目录',
  darkModeSwitchTitle: '切换到深色主题',
  lightModeSwitchTitle: '切换到浅色主题'
}

const enTheme = {
  siteTitle: 'Spinal',
  nav: [
    { text: 'Quick Start', link: '/en/guide/quickstart' },
    { text: 'Download', link: '/en/guide/download' },
    { text: 'App Examples', link: '/en/apps/' },
    { text: 'Framework', items: [
      { text: 'Architecture', link: '/en/reference/architecture' },
      { text: 'Protocols', link: '/en/reference/protocol' }
    ] },
    { text: 'Developer Guide', link: '/en/contribute/' },
    { text: 'Roadmap', link: '/en/reference/roadmap' }
  ],
  sidebar: [
    { text: 'Using Spinal', items: [
      { text: 'Quick Start', link: '/en/guide/quickstart' },
      { text: 'Download & update', link: '/en/guide/download' },
      { text: 'Interactive examples', link: '/en/guide/scenes' },
      { text: 'Mobile App', link: '/en/guide/mobile' },
      { text: 'Hardware', link: '/en/guide/organs' },
      { text: 'App Examples', link: '/en/apps/' },
      { text: 'Personal and Official Apps', link: '/en/apps/ownership' },
      { text: 'Sync a Price Tag', link: '/en/apps/price-tag-scene' }
    ] },
    { text: 'Developer Guide', items: [
      { text: 'Start Here', link: '/en/contribute/' },
      { text: 'First Signal', link: '/en/contribute/first-signal' },
      { text: 'Code Map', link: '/en/contribute/codebase' },
      { text: 'Advanced Setup', link: '/en/contribute/advanced' },
      { text: 'Connect Hardware', link: '/en/contribute/hardware' },
      { text: 'Build a Host App', link: '/en/contribute/host-app' },
      { text: 'Build an On-device ELF', link: '/en/contribute/elf' }
    ] },
    { text: 'Reference', items: [
      { text: 'Architecture', link: '/en/reference/architecture' },
      { text: 'Compatibility', link: '/en/reference/compatibility' },
      { text: 'Protocols', link: '/en/reference/protocol' },
      { text: 'EE05 Delta Updates', link: '/en/reference/ee05-delta-ota' },
      { text: 'Roadmap', link: '/en/reference/roadmap' },
      { text: 'Release Status', link: '/en/reference/delivery-plan' }
    ] }
  ]
}

export default defineConfig({
  head: [['link', { rel: 'icon', href: base + 'spinal.svg', type: 'image/svg+xml' }]],
  base,
  buildEnd({ outDir }) {
    writeFileSync(resolve(outDir, 'START.html'), demoHTML())
  },
  vite: {
    plugins: [{
      name: 'spinal-offline-demo',
      configureServer(server) {
        server.middlewares.use((req, res, next) => {
          if (req.url?.split('?')[0] !== base + 'START.html') return next()
          res.setHeader('Content-Type', 'text/html; charset=utf-8')
          res.end(demoHTML())
        })
      },
    }],
  },
  cleanUrls: true,
  appearance: 'dark',
  markdown: {
    config(md) {
      md.core.ruler.push('spinal-install-prompt', state => {
        for (const token of state.tokens) {
          if (token.type === 'fence' && token.info.trim() === 'text spinal-install-prompt') {
            token.info = 'text'
            token.content = installPrompt(installSource, state.env.localeIndex === 'en') + '\n'
          }
        }
      })
    }
  },
  locales: {
    root: { label: '简体中文', lang: 'zh-CN', title: 'Spinal 脊髓', description: '给你的 AI 一副身体。', themeConfig: zhTheme },
    en: { label: 'English', lang: 'en', title: 'Spinal', description: 'Give your AI a body.', themeConfig: enTheme }
  },
  themeConfig: {
    installSource,
    release,
    socialLinks: installSource?.startsWith('https://github.com/')
      ? [{ icon: 'github', link: installSource }]
      : [],
    search: {
      provider: 'local',
      options: {
        locales: {
          root: {
            translations: {
              button: { buttonText: '搜索文档', buttonAriaLabel: '搜索文档' },
              modal: {
                displayDetails: '显示详细结果',
                resetButtonTitle: '清空搜索',
                backButtonTitle: '关闭搜索',
                noResultsText: '未找到结果',
                footer: { selectText: '打开', navigateText: '切换', closeText: '关闭' }
              }
            }
          }
        }
      }
    }
  }
})
