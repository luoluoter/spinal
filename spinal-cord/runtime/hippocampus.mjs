// Loaded on demand by both local maps. No contents, names of files or profile
// identifiers are requested, and the live response stays out of map snapshots.
const palette = ['#bea9ff', '#8ef1c0', '#ffc681', '#83c9ff', '#eda9ac', '#86d2d2']
const number = value => Number.isSafeInteger(value) && value >= 0
function size(bytes) {
  const power = bytes ? Math.min(Math.floor(Math.log2(bytes) / 10), 4) : 0
  const amount = +(bytes / 1024 ** power).toFixed(power ? 1 : 0)
  return amount + ' ' + ['B', 'KiB', 'MiB', 'GiB', 'TiB'][power]
}
function duration(seconds) {
  if (seconds >= 3600 && seconds % 3600 === 0) return seconds/3600 + ' 小时'
  if (seconds >= 60 && seconds % 60 === 0) return seconds/60 + ' 分钟'
  return seconds + ' 秒'
}

const dialog = document.createElement('dialog')
dialog.id = 'hippocampus'
dialog.setAttribute('aria-labelledby', 'hc-title')
dialog.innerHTML = `
<style>
#hippocampus {
  color-scheme:dark; color:#eff5f2; background:radial-gradient(ellipse 65% 65% at 23% 34%,#282d46,transparent),#101f26;
  font:15px/1.5 system-ui,sans-serif; border:1px solid #586277; border-radius:24px; width:min(690px,95vw);
  max-height:92svh; padding:0; overscroll-behavior:contain; overflow-wrap:anywhere; font-variant-numeric:tabular-nums;
}
#hippocampus::backdrop {background:#040e16bc; backdrop-filter:blur(4px)}
#hippocampus button {font:inherit; padding:0; border:0; background:transparent; color:#b7eddb; border-radius:6px}
#hippocampus button:is(:hover,:focus-visible) {color:white; background:#ffffff0b}
#hippocampus :focus-visible {outline:2px solid #b9abff}
#hippocampus .hc-top {position:sticky; top:0; z-index:1; display:flex; align-items:center; gap:12px; padding:12px 20px;
  border-bottom:1px solid #c1d4ec21; background:#11212af7}
#hippocampus h2 {font-size:1.3em; margin:0}
#hippocampus .hc-top span {color:#acc3ca; font-size:.85em; margin-right:auto}
#hippocampus .hc-top button {min-width:40px; min-height:40px}
#hippocampus .hc-top .hc-close {font-size:1.6em; line-height:1}
#hippocampus .hc-main {padding:16px 26px 22px}
#hippocampus .hc-space {display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.1fr); gap:20px; align-items:start}
#hippocampus .hc-dial {position:relative; width:min(100%,252px); aspect-ratio:1; display:grid; place-items:center;
  margin:auto; align-self:start; text-align:center; isolation:isolate; color:#e5e2ff}
#hippocampus .hc-dial svg {position:absolute; inset:0; z-index:-1; width:100%; height:100%; overflow:visible}
#hippocampus .hc-dial strong {display:block; font-size:1.55em; letter-spacing:-.03em; color:#fff; font-weight:650}
#hippocampus .hc-dial span {font-size:.88em; display:block; max-width:10em; color:#d9d3f7}
#hippocampus .hc-breakdown {align-self:center}
#hippocampus .hc-line {display:flex; width:100%; gap:10px; padding:9px 6px; align-items:center; text-align:left; color:#cddfe4; white-space:normal}
#hippocampus .hc-line:before {content:''; width:9px; height:9px; flex:none; border-radius:50%; background:var(--tone)}
#hippocampus .hc-line[aria-pressed=true] {color:white; background:#ffffff0d}
#hippocampus .hc-line[aria-pressed=true]:before {box-shadow:0 0 0 3px #223343,0 0 0 4px var(--tone)}
#hippocampus .hc-line b {margin-left:auto; white-space:nowrap; color:#e5edf2; font-weight:550}
#hippocampus summary {cursor:pointer; color:#b7eddb; padding:9px 6px}
#hippocampus .hc-meta {display:grid; grid-template-columns:auto 1fr; gap:8px 14px; border-top:1px solid #c1d4ec25;
  padding:15px 0 0; margin:10px 0; font-size:.94em}
#hippocampus dt {color:#aebfc6}
#hippocampus dd {margin:0; color:#edf6f2}
#hippocampus p {font-size:.9em; color:#afc4ca; margin:8px 0}
#hippocampus .hc-action {padding:10px 0 0; font-weight:600; white-space:normal}
#hippocampus .hc-tip {color:#ffda9b}
#hippocampus .hc-error {display:block; padding:32px 24px}
#hippocampus [hidden] {display:none}
#hippocampus .hc-dial circle[stroke-width="10"][pathLength] {cursor:pointer}
@media(max-width:560px) {
  #hippocampus {font-size:14px; border-radius:18px}
  #hippocampus .hc-space {grid-template-columns:100%; gap:4px}
  #hippocampus .hc-dial {width:min(215px,65vw)}
  #hippocampus .hc-top {padding:6px 12px; gap:6px}
  #hippocampus .hc-main {padding:12px 15px 20px}
  #hippocampus .hc-line {padding-block:8px}
  #hippocampus .hc-meta {gap:7px 10px}
}
@media(prefers-reduced-motion:no-preference) {
  #hippocampus[open] {animation:hc-in .22s ease-out}
  #hippocampus .hc-dial svg {animation:hc-turn .52s ease-out}
  #hippocampus .hc-dial circle {transition:opacity .15s}
}
@keyframes hc-in {from{opacity:0; transform:translateY(8px)}}
@keyframes hc-turn {from{opacity:.3; transform:rotate(-18deg)}}
</style>
<div class="hc-top">
  <h2 id="hc-title">海马体</h2><span>本机数据</span>
  <button type="button" class="hc-refresh">刷新</button>
  <button type="button" class="hc-close" aria-label="关闭海马体" autofocus>×</button>
</div>
<output class="hc-error" role="status"></output>
<div class="hc-exchange" hidden></div>
<div class="hc-main" hidden>
  <div class="hc-space">
    <div class="hc-dial">
      <svg viewBox="0 0 220 220" aria-hidden="true" fill="none">
        <circle cx="110" cy="110" r="105" stroke="#c2caff77" stroke-width="4" stroke-dasharray="1 10"/>
        <circle cx="110" cy="110" r="92" stroke="#39485b" stroke-width="10"/>
        <g transform="rotate(-90 110 110)"></g>
        <circle cx="110" cy="110" r="76" stroke="#b9c8e744"/>
      </svg>
      <div aria-live="polite"><span></span><strong></strong><span></span></div>
    </div>
    <div class="hc-breakdown"></div>
  </div>
  <button type="button" class="hc-action hc-sync">与手机同步记忆 ↗</button>
  <dl class="hc-meta"></dl>
  <p class="hc-tip"></p>
  <p>这里只统计本机备份目录。换机前请将已验证的加密归档另存到安全位置。</p>
  <p>在 Mac 上可双击源码目录的 <code>spinal-cord/backup.command</code>，在本机输入口令。</p>
  <button type="button" class="hc-action">复制加密备份请求 ↗</button>
  <p class="hc-request" hidden></p>
</div>`
document.body.append(dialog)
const find = selector => dialog.querySelector(selector)

function drawDistribution(total, categories) {
  const arcs = find('svg g')
  const list = find('.hc-breakdown')
  const more = document.createElement('details')
  const rows = categories.filter(item => item.bytes || item.files).sort((a,b) => b.bytes - a.bytes)
  list.replaceChildren()
  arcs.replaceChildren()
  let offset = 0
  let selected
  function select(index) {
    selected = index
    const row = rows[index]
    const amount = row ? row.bytes : total
    const percent = total ? 100 * amount / total : 0
    find('.hc-dial span').textContent = row ? row.label : '本机占用'
    find('.hc-dial strong').textContent = size(amount)
    find('.hc-dial span:last-child').textContent = row ?
      (percent > 0 && percent < .1 ? '<0.1' : +percent.toFixed(1)) + '% · ' + row.files + ' 个文件' :
      rows.length + ' 类数据'
    list.querySelectorAll('button').forEach((line,i) => line.setAttribute('aria-pressed', String(i === index)))
    Array.from(arcs.children).forEach((arc,i) => arc.setAttribute('opacity', !row || index === i ? 1 : .22))
  }
  rows.forEach((row,i) => {
    if (i === 4) {
      const summary = document.createElement('summary')
      summary.textContent = '其余 ' + (rows.length - i) + ' 类'
      more.append(summary)
      list.append(more)
      more.ontoggle = () => { if (!more.open && selected >= 4) select() }
    }
    const color = palette[i % palette.length]
    const share = total ? (100 * row.bytes / total) : 0
    const arc = document.createElementNS('http://www.w3.org/2000/svg', 'circle')
    const length = Math.max(share - Math.min(.5, share / 8), 0)
    for (const [key,value] of Object.entries({cx:110,cy:110,r:92,pathLength:100,stroke:color,
      'stroke-width':10,'stroke-dasharray':length + ' ' + (100-length),'stroke-dashoffset':-offset})) {
      arc.setAttribute(key, value)
    }
    arcs.append(arc)
    offset += share
    const button = document.createElement('button')
    button.className = 'hc-line'
    button.style.setProperty('--tone', color)
    button.type = 'button'
    const bytes = document.createElement('b')
    bytes.textContent = size(row.bytes)
    button.append(row.label, bytes)
    button.onclick = () => select(i === selected ? undefined : i)
    arc.onclick = button.onclick
    const parent = i < 4 ? list : more
    parent.append(button)
  })
  if (!rows.length) list.textContent = '本机目录暂无数据'
  select()
}

function render(data) {
  const {categories, total_bytes, personal_projects, memory_entries, history, backups, warnings} = data
  if (data.schema !== 1 || !number(total_bytes) || !(number(personal_projects) || personal_projects === null) ||
      !(number(memory_entries) || memory_entries === null) || !Array.isArray(categories) ||
      !categories.every(item => typeof item.label === 'string' && number(item.files) && number(item.bytes)) ||
      !['memory','sqlite'].includes(history.mode) || !number(history.max_bytes) || !number(history.retention_seconds) ||
      !number(backups.portable) || !number(backups.encrypted) || !Array.isArray(warnings)) throw Error()
  drawDistribution(total_bytes, categories)
  const meta = find('.hc-meta')
  meta.replaceChildren()
  function line(label, text) {
    const dt = document.createElement('dt')
    const dd = document.createElement('dd')
    dt.textContent = label
    dd.textContent = text
    meta.append(dt, dd)
  }
  line('个人项目', number(personal_projects) ? personal_projects + ' 个' : '暂时无法读取')
  line('长期记忆', number(memory_entries) ? memory_entries + ' 条' : '暂时无法读取')
  const retention = history.mode === 'memory' ? '内存暂存，重启清空' : '已选信号存入本机数据库'
  const count = number(history.entries) ? history.entries + ' 条' : '条数暂不可用'
  line('信号历史', count + ' · ' + retention + ' · 最长 ' + duration(history.retention_seconds) + ' · 上限 ' + size(history.max_bytes))
  line('本机备份', '迁移包 ' + backups.portable + ' 份 · 加密归档 ' + backups.encrypted + ' 份')
  if (backups.encrypted) {
    const date = typeof backups.verified_at === 'string' ? Date.parse(backups.verified_at) : NaN
    line('上次验证', Number.isFinite(date) ? new Date(date).toLocaleString('zh-CN', {hour12:false}) : '尚无可用的验证记录')
  }
  const tip = find('.hc-tip')
  const messages = warnings.filter(item => typeof item === 'string')
  tip.textContent = messages.length ? messages.join('。') + '。' : ''
  tip.hidden = !tip.textContent
}

let request
async function refresh() {
  request?.abort()
  const controller = request = new AbortController()
  const timer = setTimeout(() => controller.abort(), 10000)
  const status = find('output')
  status.hidden = false
  status.textContent = '正在读取本机数据…'
  find('.hc-main').hidden = true
  find('.hc-request').hidden = true
  try {
    const response = await fetch('/v1/hippocampus/overview', {
      headers:{'X-Spinal-Hippocampus':'1'}, cache:'no-store', signal:controller.signal,
    })
    if (!response.ok) throw Error()
    const data = await response.json()
    if (request !== controller || !dialog.open) return
    render(data)
    find('.hc-main').hidden = false
    status.hidden = true
  } catch {
    if (request === controller) status.textContent = '暂时读不到本机海马体。请确认已连接支持此功能的脊髓服务，再点刷新。'
  } finally {
    clearTimeout(timer)
  }
}

find('.hc-refresh').onclick = refresh
find('.hc-close').onclick = () => dialog.close()
let stopExchange
function leaveExchange() {
  stopExchange?.()
  stopExchange = null
  find('.hc-exchange').hidden = true
  find('.hc-refresh').hidden = false
  if (dialog.open) refresh()
}
dialog.onclose = () => { request?.abort(); leaveExchange() }
find('.hc-sync').onclick = async () => {
  try {
    const {exchange} = await import('./memory_sync.mjs')
    if (!dialog.open || stopExchange) return
    request?.abort()
    find('.hc-main').hidden = find('.hc-refresh').hidden = true
    find('.hc-exchange').hidden = false
    dialog.scrollTop = 0
    stopExchange = exchange(find('.hc-exchange'),leaveExchange)
  } catch {
    leaveExchange()
    find('.hc-request').textContent = '同步模块暂不可用，请更新脊髓服务后重试。'
    find('.hc-request').hidden = false
  }
}
find('.hc-action:not(.hc-sync)').onclick = async () => {
  const prompt = '请帮我在本机创建并验证海马体加密备份，包含我的个人应用源码，由我在本机输入口令。'
  const message = find('.hc-request')
  try {
    await navigator.clipboard.writeText(prompt)
    message.textContent = '已复制。粘贴给 AI 助手，口令请在本机输入。'
  } catch {
    message.textContent = prompt
  }
  message.hidden = false
}
export function openHippocampus() {
  if (dialog.open) return
  dialog.showModal()
  dialog.scrollTop = 0
  refresh()
}
