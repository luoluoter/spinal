const FRAME_INTERVAL_MS = 1000 / 30
const DISCOVERY_INTERVAL_MS = 1500

function boardImage(summary, title) {
  const canvas = document.createElement('canvas')
  canvas.width = 800
  canvas.height = 480
  const ctx = canvas.getContext('2d')
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, 800, 480)
  ctx.fillStyle = '#000'
  ctx.font = 'bold 52px sans-serif'
  ctx.fillText(title, 48, 100)
  ctx.fillRect(48, 130, 704, 4)
  ctx.font = '26px sans-serif'
  let line = ''
  let y = 191
  for (const char of summary.replace(/\s+/gu, ' ')) {
    if (ctx.measureText(line + char).width > 704) {
      ctx.fillText(line, 48, y)
      y += 32
      line = ''
    }
    line += char
  }
  if (line) ctx.fillText(line, 48, y)
  return canvas
}

async function submit(kind, organ, canvas, session, taskId) {
  const image = canvas.toDataURL('image/png').split(',')[1]
  const headers = {'X-Body-Pet': '1', 'X-Body-Pet-Session': session}
  if (taskId) headers['X-Body-Pet-Task'] = taskId
  const response = await fetch(`./api/display/${kind}/${encodeURIComponent(organ)}`, {
    method: 'POST',
    headers,
    body: image,
  })
  const result = await response.json()
  if (!response.ok) throw new Error(result.error || '设备未确认刷新')
  return result
}

export function connectHardware(canvases, {report, onTask, onTouch, onButton}) {
  const session = crypto.randomUUID()
  const slots = Array(canvases.length).fill(null)
  let targets = {lcds: [], boards: []}
  let active = false
  let taskSeen
  let lastFrame = -Infinity
  let sending = false
  const lcdErrors = new Set()
  const confirmed = new Set()
  let boardStatus = ''
  let lastReport = ''

  function updateReport() {
    const screens = canvases.map((_, i) => {
      const name = i === 0 ? '左屏' : '右屏'
      const id = targets.lcds[i]
      if (!id) return `${name}：模拟`
      const state = lcdErrors.has(id) ? '模拟备用，LCD 暂未确认' : confirmed.has(id) ? 'LCD147 已确认' : 'LCD147 等待首帧'
      return `${name}：${state}（${id}）`
    })
    const message = [...screens, boardStatus || (targets.boards.length ? '墨水屏待命' : '墨水屏未就绪'),
      active ? '' : '电脑预览'].filter(Boolean).join(' · ')
    if (message !== lastReport) {
      lastReport = message
      report(message)
    }
  }

  async function discover() {
    try {
      const response = await fetch('./api/status', {cache: 'no-store', headers: {'X-Body-Pet-Session': session}})
      if (!response.ok) throw new Error('脊髓未响应')
      const next = await response.json()
      for (const id of next.lcds) {
        const openSlot = slots.indexOf(null)
        if (openSlot !== -1 && !slots.includes(id)) slots[openSlot] = id
      }
      active = next.active
      targets = {lcds: slots.map(id => next.lcds.includes(id) ? id : null), boards: next.boards}
      if (next.task && next.task.id !== taskSeen && onTask(next.task, next.acknowledgement)) taskSeen = next.task.id
      updateReport()
    } catch {
      targets = {lcds: [], boards: []}
      active = false
      boardStatus = ''
      updateReport()
    } finally {
      setTimeout(discover, DISCOVERY_INTERVAL_MS)
    }
  }

  discover()
  return {
    singleViewport() {
      if (targets.lcds.filter(Boolean).length !== 1) return null
      return targets.lcds.findIndex(Boolean)
    },
    async talk(organ, action) {
      const response = await fetch(`./api/voice/${encodeURIComponent(organ)}/${action}`, {
        method: 'POST',
        headers: {'X-Body-Pet': '1', 'X-Body-Pet-Session': session},
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.error || '没听清')
      return result
    },
    async acknowledge(taskId) {
      const response = await fetch(`./api/ack/${encodeURIComponent(taskId)}`, {
        method: 'POST',
        headers: {'X-Body-Pet': '1', 'X-Body-Pet-Session': session},
      })
      if (!response.ok) throw new Error('脊髓未确认收到你的回应')
      return response.json()
    },
    frame(now) {
      if (!active || sending || !targets.lcds.some(Boolean) || now - lastFrame < FRAME_INTERVAL_MS) return
      lastFrame = now
      sending = true
      // 同步取出两张裁图，各屏各发一份。等当前批次结束，再取最新帧。
      Promise.allSettled(targets.lcds.map(async (organ, index) => {
        if (!organ) return
        try {
          const result = await submit('lcd', organ, canvases[index], session)
          for (const [x, y, phase] of result.touches ?? []) {
            if (phase === 0) onTouch?.(organ, index, x, y)
          }
          for (const button of result.buttons ?? []) onButton?.(organ, index, button)
          confirmed.add(organ)
          lcdErrors.delete(organ)
        } catch {
          lcdErrors.add(organ)
        }
      })).finally(() => {
        sending = false
        updateReport()
      })
    },
    async board(summary, blocked = false, taskId = null) {
      if (!active || !targets.boards.length) return
      boardStatus = '墨水屏刷新中'
      updateReport()
      try {
        await submit('board', targets.boards[0], boardImage(summary, blocked ? '需要你处理' : '任务已完成'), session, taskId)
        boardStatus = '墨水屏已确认刷新'
      } catch {
        boardStatus = '墨水屏未确认刷新，摘要保留在信箱'
      }
      updateReport()
    },
  }
}
