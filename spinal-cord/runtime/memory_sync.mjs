// Loaded only after the local user opens the exchange. Nothing goes in storage or URLs.
const make = (tag, text, cls = '') => {
  const node = document.createElement(tag)
  node.className = cls
  node.textContent = text
  return node
}
const button = (label, run, cls) => {
  const node = make('button', label, cls)
  node.type = 'button'
  node.onclick = run
  return node
}
const tab = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('')
async function post(action, body = {}) {
  const response = await fetch('/v1/hippocampus/sync/' + action, {
    method:'POST', cache:'no-store', redirect:'error', keepalive:action === 'stop',
    headers:{'X-Spinal-Pairing':tab, 'Content-Type':'application/json'},
    body:JSON.stringify(body), signal:AbortSignal.timeout(8000),
  })
  const result = await response.json()
  if (!response.ok) throw Error(result.error || '操作未完成，请重试')
  return result
}
export function exchange(root, closeView) {
  root.innerHTML = `
<style>
#hippocampus .sync {padding:0 22px 20px; min-height:255px}
#hippocampus .sync h3 {font-size:1.08em; margin:4px 0 10px}
#hippocampus .sync .choice>div {min-width:0}
#hippocampus .sync button {white-space:normal; overflow-wrap:anywhere; min-width:0; min-height:44px; padding:6px 12px; border-radius:16px}
#hippocampus .sync button:disabled {opacity:.55; cursor:default}
#hippocampus .sync .bright {color:#161c2e; background:#beb4ff; font-weight:650}
#hippocampus .sync .choice {display:flex; align-items:center; gap:12px; text-align:left; width:100%;
  border-radius:0; border-top:1px solid #c1d4ec23; padding:10px 3px}
#hippocampus .choice:before {content:""; width:12px; height:12px; border:1px solid #c3afff; flex:none; border-radius:50%; margin:0 4px}
#hippocampus .choice[aria-pressed=true]:before {background:#c3afff; box-shadow:0 0 0 3px #222236,0 0 0 4px #c3afff}
#hippocampus .choice span {display:block; color:#c3cfd4; font-size:.9em}
#hippocampus .sync .pair {display:flex; align-items:center; justify-content:center; gap:16px; flex-wrap:wrap}
#hippocampus .pair img {width:min(240px,100%); border-radius:18px; box-shadow:0 0 30px #9789ee35}
#hippocampus .pair div {flex:1 1 210px}
#hippocampus .sync footer {position:sticky; bottom:0; z-index:1; background:#101f26; padding:10px 0; display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px}
#hippocampus .sync article {border-top:1px solid #c1d4ec33; padding:13px 0}
#hippocampus .sync output {display:block; color:#ffda9b; margin-top:8px}
#hippocampus .sync select {font:inherit; color:inherit; max-width:100%; padding:6px; background:#11212a}
</style>
<section class="sync">
  <h3>与手机同步</h3>
  <div class="hc-sync-stage">正在读取可选记忆…</div>
  <output role="status"></output>
  <footer></footer>
</section>`
  const stage = root.querySelector('.hc-sync-stage'), footer = root.querySelector('footer')
  const message = root.querySelector('output'), selected = new Map()
  let stopped = false, busy = false, active = false, allow = false, timer, previous, revision = 0
  function end() {
    stopped = true
    clearTimeout(timer)
    window.removeEventListener('pagehide', end)
    if (active) post('stop').catch(()=>{})
    root.replaceChildren()
  }
  function back() { end(); closeView() }
  window.addEventListener('pagehide', end)
  async function run(task) {
    if (busy || stopped) return
    revision++
    busy = true
    message.textContent = ''
    try { await task() }
    catch (err) {
      if (!stopped) message.textContent = err instanceof TypeError || err.name === 'TimeoutError' ?
        '本机服务暂时无响应。请检查连接后再重试。' : err.message
    } finally { busy = false }
  }
  function showSession(data) {
    if (stopped) return
    const {status, pending} = data
    if (status === 'idle') {
      active = false
      stage.replaceChildren(make('p','本次同步已结束。已保存的记忆仍在各自设备上。'))
      footer.replaceChildren(button('回到海马体', back))
      return
    }
    if (status === 'waiting' && data.qr) {
      const pair = make('div','','pair'), img = make('img','')
      img.src = data.qr
      img.alt = '单次配对二维码，请勿转发'
      const help = make('div','')
      help.append(make('strong','用安卓 App 扫码'),make('p','神经地图 → Pi 大脑 → 海马体 → 扫码配对'),
        make('p','请在同一局域网使用，不要分享或截图二维码。'),make('p','若扫码超时，请检查两台设备是否允许局域网通信。'))
      pair.append(img,help)
      stage.replaceChildren(pair)
    }
    const marker = JSON.stringify(pending)
    if (status === 'paired' && previous !== marker) {
      previous = marker
      stage.replaceChildren(make('strong','手机已连接 · 已选 ' + selected.size + ' 条'))
      stage.append(make('p',pending.length ? '逐条核对，只有接受的建议会写入电脑。' : '等待手机提交。手机可单独保留副本，随时结束连接。'))
      for (const row of pending) {
        const item = make('article','')
        item.append(make('b',row.title))
        if (row.local_note != null) item.append(make('p','电脑 · ' + row.local_note))
        item.append(make('p','手机 · ' + row.note))
        function decide(accept) {
          return ()=>run(async()=>{
            const next = await post('resolve', {id:row.id,accept})
            showSession(next)
            message.textContent = accept ? '已保存到这台电脑。' : '已拒绝，电脑记忆没有改动。'
          })
        }
        if (row.conflict) item.append(make('p','电脑记录已变化。请拒绝这条建议，重新配对后再比较。','hc-tip'))
        else item.append(button(row.memory_id ? '接受修改' : '接受新记忆',decide(true),'bright'))
        item.append(button('拒绝',decide(false)))
        stage.append(item)
      }
    }
    if (!footer.querySelector('time')) {
      const stop = button('结束同步', () => run(async()=>{
        await post('stop')
        active = false
        back()
      }))
      footer.replaceChildren(make('time',''),stop)
    }
    footer.querySelector('time').textContent = (status === 'waiting' ? '扫码剩余 ' : '连接剩余 ') + data.expires_in + ' 秒'
  }
  function poll() {
    if (stopped || !active) return
    timer = setTimeout(async()=>{
      if (!busy && !stopped) {
        const seen = revision
        try {
          const data = await post('status')
          if (seen === revision && active && !stopped) showSession(data)
        } catch {
          if (seen === revision && active && !stopped) message.textContent = '连接中断，正在重新确认同步状态。'
        }
      }
      poll()
    },1500)
  }
  function choice(title,note,toggle) {
    const b = button('',()=>{
      if (busy) return
      const pressed = b.getAttribute('aria-pressed') !== 'true'
      if (toggle(pressed) === false) return
      b.setAttribute('aria-pressed',String(pressed))
      update()
    },'choice')
    const block = make('div', title)
    block.append(make('span',note))
    b.append(block)
    b.setAttribute('aria-pressed','false')
    return b
  }
  const net = make('select','')
  net.setAttribute('aria-label','与手机相连的本机网络')
  const start = button('生成配对码',()=>run(async()=>{
    active = true
    try {
      const data = await post('start',{address:net.value,selected:Object.fromEntries(selected),allow_new:allow})
      if (stopped) { post('stop').catch(()=>{}); return }
      showSession(data)
      poll()
    } catch (err) {
      await post('stop').catch(()=>{})
      active = false
      throw err
    }
  }),'bright')
  function update() {
    start.disabled = !net.value || (!allow && !selected.size)
    start.textContent = selected.size ? '分享 ' + selected.size + ' 条 · 生成配对码' : allow ? '只接收 · 生成配对码' : '生成配对码'
  }
  async function options(offset=0) {
    const data = await post('options',{offset})
    if (stopped) return
    if (offset === 0) {
      stage.replaceChildren(make('p','只分享选中的记忆。手机可发回修改建议，写入前由你在电脑上确认。'))
      for (const address of data.addresses) net.add(new Option(address,address))
      if (!net.value) stage.append(make('p','没有找到局域网。请让电脑和手机连到同一个 Wi-Fi，再重新打开配对。','hc-tip'))
      if (data.addresses.length>1) stage.append(make('p','检测到多个网络，选择与手机相连的本机地址。'),net)
      stage.append(choice('接收手机上的新记忆','手机可以申请新增。现有记忆不会被覆盖。',v=>{allow=v}))
      if (!data.memories.length) stage.append(make('p','电脑还没有长期记忆。可以先让 Agent 记住一条偏好，或选择上方的接收选项。'))
      footer.replaceChildren(button('返回概览',back), start)
      update()
    }
    stage.querySelector('.more')?.remove()
    for (const row of data.memories) stage.append(choice(row.title,row.note,enabled=>{
      if (enabled && selected.size>=50) { message.textContent='一次最多分享 50 条。'; return false }
      if (enabled) selected.set(row.memory_id,row.revision)
      else selected.delete(row.memory_id)
    }))
    if (data.next_offset!=null) stage.append(button('更多记忆',()=>run(()=>options(data.next_offset)),'more'))
  }
  footer.replaceChildren(button('返回概览',back))
  run(()=>options())
  return end
}
