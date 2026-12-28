import {connectHardware} from './hardware.mjs'
import {drawPet, landscape, MAILBOX, GROUND} from './art.mjs'
import {captureRegions, drawAdjacentViewports, selection} from './capture.mjs'

const options = new URLSearchParams(location.search)
const element = id => document.getElementById(id)
const scene = element('scene')
const display = scene.getContext('2d')
const lcdPreview = element('lcd-preview')
const lcdDisplays = Array.from(lcdPreview.querySelectorAll('canvas'), canvas => canvas.getContext('2d'))
const frame = document.createElement('canvas')
frame.width = scene.width
frame.height = scene.height
const ctx = frame.getContext('2d')
const background = document.createElement('canvas')
background.width = scene.width
background.height = scene.height
landscape(background.getContext('2d'))

const pet = {species: 'otter', x: 68, target: 68, direction: 1, moving: false, step: 0, carrying: false}
const PATROL_MARGIN = 40 // 转身时给尾巴留出空间
const mailbox = []
const regions = []
let previewWalk = false
let pending = ''
let waitingForHelp = false
let deliveredTaskId
let helpTaskId
let hardware
let drag = null
let previous = null
let dialogue = null
let lastReply = null
const delay = ms => new Promise(resolve => setTimeout(resolve, ms))

async function talk(organ, viewport) {
  if (dialogue) return
  dialogue = {phase: 'prompt', text: '嗯哼？', viewport}
  try {
    await delay(320)
    await hardware.talk(organ, 'start')
    dialogue.phase = 'listening'
    dialogue.text = '在听'
    while ((await hardware.talk(organ, 'status')).listening) await delay(180)
    dialogue.phase = 'thinking'
    dialogue.text = '在想'
    let result = await hardware.talk(organ, 'finish')
    if (result.agent_id) {
      const action = `agent-${result.agent_id}`
      dialogue.text = result.reply
      do {
        await delay(550)
        result = await hardware.talk(organ, action)
        dialogue.text = result.reply
      } while (result.state === 'queued' || result.state === 'running')
    }
    dialogue.text = result.reply
    if (result.detail) status(result.detail)
  } catch (error) {
    dialogue.text = error.message.slice(0, 10)
  }
  dialogue.phase = 'reply'
  lastReply = {...dialogue}
  const shown = dialogue
  await delay(2800)
  if (dialogue === shown) dialogue = null
}

function drawDialogue(now) {
  const {phase, viewport} = dialogue
  const dots = phase === 'listening' || phase === 'thinking'
  const width = frame.width / lcdDisplays.length
  ctx.font = 'bold 13px system-ui, sans-serif'
  const w = Math.ceil(ctx.measureText(dialogue.text).width) + (dots ? 36 : 16)
  const x = Math.max(viewport * width + 4, Math.min((viewport + 1) * width - w - 4, pet.x - w / 2))
  const y = GROUND - 69
  ctx.fillStyle = '#fff0cf'
  ctx.strokeStyle = '#462a28'
  ctx.lineWidth = 1
  ctx.fillRect(x, y, w, 20)
  ctx.strokeRect(x + .5, y + .5, w - 1, 19)
  const tail = Math.max(x + 5, Math.min(x + w - 8, pet.x))
  ctx.beginPath()
  ctx.moveTo(tail, y + 19)
  ctx.lineTo(tail + 3, y + 25)
  ctx.lineTo(tail + 7, y + 19)
  ctx.fill()
  ctx.stroke()
  ctx.fillStyle = '#462a28'
  ctx.fillText(dialogue.text, x + 8, y + 14)
  if (dots) {
    for (let i = 0; i < 3; i++) {
      const pulse = Math.floor(now / (phase === 'listening' ? 110 : 220)) % 3
      const h = phase === 'listening' && i === pulse ? 10 : 3
      ctx.fillStyle = i === pulse ? '#a44637' : '#b4805f'
      ctx.fillRect(x + w - 24 + i * 5, y + 11 - h / 2, 3, h)
    }
  }
}

const petButtons = [...document.querySelectorAll('[data-pet]')]

function selectPet(species) {
  if (!petButtons.some(button => button.dataset.pet === species)) return
  pet.species = species
  for (const button of petButtons) {
    button.setAttribute('aria-pressed', String(button.dataset.pet === species))
  }
  try { localStorage.setItem('body.pet.species', species) } catch { /* preview without storage */ }
}

let savedPet
try { savedPet = localStorage.getItem('body.pet.species') } catch { /* preview without storage */ }
selectPet(options.get('pet') || savedPet)
for (const button of petButtons) button.onclick = () => selectPet(button.dataset.pet)

function status(message) {
  element('status').textContent = message
}

function walk(x) {
  pet.target = Math.min(375, Math.max(25, x))
  if (pet.target !== pet.x) pet.direction = Math.sign(pet.target - pet.x)
}

function patrol() {
  const viewport = hardware?.singleViewport()
  const width = frame.width / lcdDisplays.length
  const left = viewport == null ? 55 : viewport * width + PATROL_MARGIN
  const right = viewport == null ? 337 : (viewport + 1) * width - PATROL_MARGIN
  if (pet.target !== left && pet.target !== right) {
    walk(pet.x < (left + right) / 2 ? right : left)
  } else if (pet.x === pet.target) {
    walk(pet.target === left ? right : left)
  }
}

function tick(now) {
  const dt = previous === null ? 0 : Math.min(now - previous, 50)
  previous = now
  if (previewWalk && !dialogue) patrol()
  const remaining = pet.target - pet.x
  const distance = dialogue ? 0 : Math.min(Math.abs(remaining), dt * 0.085)
  pet.x += Math.sign(remaining) * distance
  pet.moving = !dialogue && Math.abs(pet.target - pet.x) > 0.1
  pet.step = Math.floor(now / 108)
  if (!dialogue && !pet.moving && pet.carrying) {
    mailbox.push(pending)
    hardware?.board(pending, waitingForHelp, deliveredTaskId)
    waitingForHelp = false
    pending = ''
    pet.carrying = false
    element('deliver').disabled = false
    element('walk').disabled = false
    element('ack').hidden = !helpTaskId
    status(helpTaskId ? '需要你处理，求助已放入信箱' : '信已送达')
  }
  ctx.drawImage(background, 0, 0)
  drawPet(ctx, pet)
  if (dialogue) drawDialogue(now)
  display.drawImage(frame, 0, 0)
  if (lcdPreview.open || hardware) drawAdjacentViewports(frame, lcdDisplays)
  hardware?.frame(now)
  if (element('capture').open) {
    const outlines = drag ? [...regions, selection(drag.start, drag.end)] : regions
    display.strokeStyle = '#fff4bc'
    display.setLineDash([4, 3])
    for (const {x, y, w, h} of outlines) display.strokeRect(x + .5, y + .5, w, h)
  }
  requestAnimationFrame(tick)
}

function point(event) {
  const bounds = scene.getBoundingClientRect()
  return {
    x: Math.max(0, Math.min(scene.width, Math.round((event.clientX - bounds.left) * scene.width / bounds.width))),
    y: Math.max(0, Math.min(scene.height, Math.round((event.clientY - bounds.top) * scene.height / bounds.height))),
  }
}

scene.addEventListener('pointerdown', event => {
  const at = point(event)
  if (!element('capture').open) {
    if (!pet.carrying) {
      stopPreview()
      walk(at.x)
    }
    return
  }
  drag = {start: at, end: at}
  scene.setPointerCapture(event.pointerId)
})
scene.addEventListener('pointermove', event => {
  if (drag) drag.end = point(event)
})
scene.addEventListener('pointerup', event => {
  if (!drag) return
  const region = selection(drag.start, point(event))
  drag = null
  if (region.w < 2 || region.h < 2) return
  regions.push(region)
  element('export').disabled = false
  element('clear').disabled = false
})
scene.addEventListener('pointercancel', () => { drag = null })
scene.addEventListener('keydown', event => {
  if (pet.carrying || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return
  event.preventDefault()
  stopPreview()
  walk(pet.target + (event.key === 'ArrowLeft' ? -24 : 24))
})
function stopPreview() {
  if (!previewWalk) return
  previewWalk = false
  element('walk').textContent = '看它走路'
  status('在小路上')
}
element('walk').onclick = () => {
  if (previewWalk) {
    stopPreview()
    walk(pet.x)
    return
  }
  previewWalk = true
  element('walk').textContent = '停止走路'
  status('正在散步')
}
function deliver(summary, blocked = false, taskId = null, acknowledged = false) {
  pending = summary.trim()
  if (!pending) {
    element('summary').focus()
    return
  }
  stopPreview()
  deliveredTaskId = taskId
  helpTaskId = blocked && !acknowledged ? taskId : null
  element('ack').hidden = true
  waitingForHelp = blocked
  pet.carrying = true
  element('walk').disabled = true
  element('deliver').disabled = true
  status('正在送信')
  walk(MAILBOX)
}
element('deliver').onclick = () => deliver(element('summary').value)
element('inbox').onclick = () => {
  const letter = element('letter')
  letter.hidden = !letter.hidden
  letter.textContent = mailbox.at(-1) ?? '信箱还是空的。'
}
element('clear').onclick = () => {
  regions.length = 0
  element('export').disabled = true
  element('clear').disabled = true
}
element('export').onclick = () => {
  captureRegions(frame, regions).forEach((url, index) => {
    const link = document.createElement('a')
    link.href = url
    link.download = `pet-region-${index + 1}.png`
    link.click()
  })
}
requestAnimationFrame(tick)
if (options.get("lcd") === "1") lcdPreview.open = true
if (options.get("walk") === "1") element("walk").click()

if (options.get('hardware') === '1') {
  lcdPreview.open = true
  const hardwareStatus = element('hardware-status')
  hardwareStatus.hidden = false
  hardware = connectHardware(lcdDisplays.map(display => display.canvas), {
    report: message => { hardwareStatus.textContent = message },
    onButton: (organ, index, button) => {
      if (button === 1 && !dialogue) void talk(organ, index)
      if (button === 2) {
        if (dialogue?.phase === 'reply') dialogue = null
        else if (!dialogue && lastReply) {
          const shown = dialogue = {...lastReply, viewport: index}
          setTimeout(() => { if (dialogue === shown) dialogue = null }, 2800)
        }
      }
    },
    onTouch: (organ, index, x, y) => {
      const width = frame.width / lcdDisplays.length
      const height = Math.round(width * 172 / 320)
      const atX = index * width + x * width / 320
      const atY = frame.height - height + y * height / 172
      if (Math.abs(atX - pet.x) <= 36 && atY >= GROUND - 51 && atY <= GROUND + 6) {
        void talk(organ, index)
      }
    },
    onTask: (task, acknowledgement) => {
      if (dialogue || pet.carrying) return false
      if (task.state === 'running') {
        helpTaskId = null
        element('ack').hidden = true
        status(task.summary)
      } else {
        deliver(task.summary, task.state === 'blocked', task.id, acknowledgement?.task_id === task.id)
      }
      return true
    },
  })
}


element('ack').onclick = async () => {
  const button = element('ack')
  button.disabled = true
  try {
    await hardware.acknowledge(helpTaskId)
    button.hidden = true
    status('已记录你的回应，等待 Agent 核验')
  } catch (error) {
    status(error.message)
  } finally {
    button.disabled = false
  }
}
