export const GROUND = 132
export const MAILBOX = 348

function rect(ctx, color, x, y, width, height) {
  ctx.fillStyle = color
  ctx.fillRect(x, y, width, height)
}

function polygon(ctx, color, points) {
  ctx.fillStyle = color
  ctx.beginPath()
  for (const [x, y] of points) ctx.lineTo(x, y)
  ctx.closePath()
  ctx.fill()
}

export function landscape(ctx) {
  for (let y = 0; y < 104; y += 4) {
    const t = y / 104
    rect(ctx, `rgb(250,${160 + Math.round(t * 58)},${126 + Math.round(t * 28)})`, 0, y, 400, 4)
  }
  rect(ctx, '#ffe2a6', 247, 22, 22, 22)
  polygon(ctx, '#cf877b', [[0,97],[65,49],[134,86],[196,60],[255,99],[306,56],[400,87],[400,110],[0,110]])
  polygon(ctx, '#ae7468', [[0,99],[50,77],[115,102],[175,83],[233,103],[298,79],[400,105],[400,116],[0,116]])
  rect(ctx, '#768055', 0, 105, 400, 55)
  rect(ctx, '#c79569', 0, 117, 400, 21)
  rect(ctx, '#ebba87', 0, 121, 400, 12)
  polygon(ctx, '#573b33', [[12,115],[20,59],[10,38],[16,30],[29,48],[42,25],[47,30],[32,62],[33,114]])
  for (let i = 0; i < 46; i++) {
    const x = (i * 37) % 122 - 18
    const y = (i * 19) % 36 - 7
    rect(ctx, ['#813f39','#a34c38','#c96a42','#e49450'][i % 4], x, y, 14 + i % 13, 8 + i % 7)
  }
  for (let i = 0; i < 57; i++) {
    const x = (i * 71) % 400
    const y = i % 3 ? 139 + (i * 7) % 19 : 108 + i % 8
    rect(ctx, ['#576347','#9a914c','#e7ba60','#f4db99'][i % 4], x, y, 2 + i % 4, 2)
  }
  rect(ctx, '#553c30', 360, 98, 6, 30)
  rect(ctx, '#49332b', 350, 83, 24, 19)
  rect(ctx, '#a44637', 352, 85, 20, 14)
  rect(ctx, '#e0a271', 354, 89, 11, 2)
}

const WALK = [
  {front: 4, rear: -4, frontLift: 0, rearLift: 0, bob: 0},
  {front: 2, rear: -2, frontLift: 0, rearLift: 2, bob: 1},
  {front: -1, rear: 1, frontLift: 0, rearLift: 3, bob: 2},
  {front: -4, rear: 4, frontLift: 0, rearLift: 0, bob: 0},
  {front: -2, rear: 2, frontLift: 2, rearLift: 0, bob: 1},
  {front: 1, rear: -1, frontLift: 3, rearLift: 0, bob: 2},
]
const INK = '#462a28'
const FUR = '#c77246'
const SHADE = '#99503b'
const LIGHT = '#e59860'
const CREAM = '#f7d7a2'

function paw(ctx, x, lift, far) {
  polygon(ctx, INK, [[x-4,-9-lift],[x+2,-9-lift],[x+5,-4-lift],
    [x+5,-1-lift],[x+3,-lift],[x-4,-lift],[x-6,-3-lift]])
  polygon(ctx, far ? SHADE : FUR, [[x-3,-8-lift],[x+1,-8-lift],[x+3,-4-lift],
    [x+3,-2-lift],[x-3,-2-lift],[x-4,-4-lift]])
  if (!far) rect(ctx, LIGHT, x, -4-lift, 3, 1)
}

function ear(ctx, x, y) {
  polygon(ctx, INK, [[x,y+3],[x+2,y],[x+7,y],[x+10,y+3],[x+10,y+8],[x,y+8]])
  polygon(ctx, FUR, [[x+1,y+4],[x+3,y+2],[x+7,y+2],[x+8,y+5],[x+8,y+7],[x+1,y+7]])
  rect(ctx, SHADE, x+3, y+4, 4, 3)
}

function letter(ctx) {
  rect(ctx, INK, 20, -24, 15, 10)
  rect(ctx, '#fff0b4', 21, -23, 13, 8)
  polygon(ctx, '#b89062', [[21,-23],[27,-19],[34,-23],[27,-18]])
}

function cat(ctx, {moving, step, carrying}) {
  const dark = '#343044', coat = '#565470', white = '#fff0d4'
  const shift = moving ? [3, 1, -2, -3, -1, 2][step % 6] : 0
  const tail = [0, 1, 2, 2, 1, 0, -1, -2, -2, -1][step % 10]
  const blink = !moving && step % 31 >= 29
  rect(ctx, '#b4805f', -21, 0, 44, 2)
  polygon(ctx, dark, [[-17,-8],[-26,-10],[-33,-17],[-36+tail,-31],
    [-32+tail,-37],[-27+tail,-37],[-30+tail,-29],[-28,-20],[-22,-15],[-16,-15]])
  polygon(ctx, white, [[-36+tail,-31],[-32+tail,-37],[-27+tail,-37],[-30+tail,-29]])
  for (const x of [-16 + shift, 10 - shift]) {
    rect(ctx, dark, x, -11, 7, 11)
    rect(ctx, white, x+1, -4, 6, 3)
  }
  polygon(ctx, dark, [[-24,-12],[-24,-22],[-18,-29],[-6,-31],[13,-24],
    [20,-14],[17,-7],[7,-5],[-18,-6]])
  polygon(ctx, coat, [[-22,-13],[-22,-21],[-17,-27],[-5,-29],[12,-22],
    [17,-13],[14,-9],[-17,-8]])
  polygon(ctx, white, [[2,-24],[15,-22],[18,-15],[14,-8],[7,-7],[2,-12]])
  polygon(ctx, dark, [[-5,-28],[-7,-46],[-4,-49],[8,-42],[15,-42],[23,-49],
    [26,-46],[25,-34],[28,-28],[24,-20],[16,-16],[2,-17],[-5,-22]])
  polygon(ctx, '#db9292', [[-4,-45],[5,-40],[-3,-38]])
  polygon(ctx, '#db9292', [[19,-40],[23,-45],[23,-38]])
  polygon(ctx, white, [[7,-29],[13,-30],[16,-27],[20,-32],[26,-27],[22,-21],
    [16,-18],[7,-19],[1,-23]])
  for (const x of [5, 19]) {
    rect(ctx, '#baeb82', x, -34, 5, blink ? 1 : 4)
    if (!blink) rect(ctx, dark, x+2, -34, 1, 4)
  }
  rect(ctx, '#b36f79', 15, -26, 3, 2)
  rect(ctx, white, -1, -26, 5, 1)
  rect(ctx, white, -2, -23, 5, 1)
  if (carrying) letter(ctx)
}

function dog(ctx, {moving, step, carrying}) {
  const dark = '#63362d', coat = '#bf6d39', gold = '#e9a45d', white = '#fff0d4'
  const shift = moving ? [4, 1, -3, -4, -1, 3][step % 6] : 0
  const bounce = moving ? [0, 1, 3, 2, 0, 0][step % 6] : 0
  const wag = [0, -4, -6, -3, 1, 4, 5, 2][step % 8]
  rect(ctx, '#b4805f', -25, 0, 51, 2)
  for (const x of [-19 + shift, 12 - shift]) {
    rect(ctx, dark, x, -12 - bounce, 8, 12)
    rect(ctx, white, x+1, -4 - bounce, 7, 3)
  }
  ctx.translate(0, -bounce)
  polygon(ctx, dark, [[-19,-17],[-27,-18],[-37,-24+wag],[-35,-30+wag],[-29,-27+wag],
    [-25,-22],[-19,-22]])
  polygon(ctx, gold, [[-26,-20],[-35,-25+wag],[-34,-28+wag],[-29,-25+wag],[-23,-21]])
  polygon(ctx, dark, [[-26,-15],[-24,-24],[-16,-31],[3,-30],[22,-24],
    [25,-13],[17,-6],[-15,-6],[-23,-9]])
  polygon(ctx, coat, [[-24,-15],[-22,-23],[-16,-29],[3,-28],[19,-23],
    [22,-14],[15,-9],[-16,-9],[-21,-11]])
  polygon(ctx, white, [[10,-25],[20,-22],[23,-14],[14,-8],[8,-9],[7,-18]])
  polygon(ctx, dark, [[-9,-28],[-7,-39],[0,-45],[16,-45],[25,-40],[28,-32],
    [32,-29],[32,-22],[25,-16],[9,-16],[-5,-21]])
  polygon(ctx, gold, [[-5,-29],[-4,-38],[2,-43],[15,-43],[23,-39],[26,-31],
    [30,-28],[30,-23],[24,-18],[10,-18],[-2,-22]])
  polygon(ctx, dark, [[-6,-41],[3,-42],[6,-35],[3,-24],[-3,-23],[-10,-29],[-10,-36]])
  polygon(ctx, coat, [[-5,-39],[2,-40],[4,-35],[1,-26],[-3,-25],[-8,-30],[-8,-35]])
  polygon(ctx, white, [[13,-29],[20,-33],[27,-30],[31,-25],[26,-20],[15,-20],[10,-23]])
  rect(ctx, dark, 14, -35, 4, 4)
  rect(ctx, dark, 26, -29, 5, 3)
  rect(ctx, dark, 23, -23, 4, 1)
  polygon(ctx, '#a1373b', [[1,-22],[17,-16],[12,-13],[6,-14],[4,-8],[-1,-9],[-3,-15]])
  rect(ctx, '#ec6260', 1, -19, 5, 3)
  if (carrying) letter(ctx)
}

export function drawPet(ctx, pet) {
  const {x, direction, moving, step, carrying, species} = pet
  if (species === 'cat' || species === 'dog') {
    ctx.save()
    ctx.translate(Math.round(x), GROUND)
    ctx.scale(direction, 1)
    if (species === 'cat') cat(ctx, pet)
    else dog(ctx, pet)
    ctx.restore()
    return
  }
  const gait = moving ? WALK[step % WALK.length] : WALK[0]
  ctx.save()
  ctx.translate(Math.round(x), GROUND)
  ctx.scale(direction, 1)

  rect(ctx, '#b4805f', -24, 0, 47, 2)
  paw(ctx, -12-gait.rear, gait.frontLift + 1, true)
  paw(ctx, 10-gait.front, gait.rearLift + 1, true)

  ctx.save()
  ctx.translate(0, -gait.bob)
  const tail = moving ? Math.round(Math.sin(step * Math.PI / 3) * 2) : 0
  polygon(ctx, INK, [[-15,-13],[-25,-12],[-32,-17+tail],[-35,-17+tail],
    [-35,-13+tail],[-30,-7],[-24,-5],[-15,-5]])
  polygon(ctx, SHADE, [[-16,-11],[-25,-10],[-33,-15+tail],[-31,-10],[-26,-7],[-17,-7]])

  polygon(ctx, INK, [[-23,-11],[-23,-20],[-18,-26],[-8,-28],[8,-25],
    [20,-18],[22,-11],[18,-5],[11,-3],[-14,-3],[-20,-6]])
  polygon(ctx, FUR, [[-21,-11],[-21,-19],[-17,-24],[-8,-26],[7,-23],
    [18,-17],[20,-11],[17,-7],[11,-5],[-13,-5],[-18,-7]])
  polygon(ctx, CREAM, [[7,-21],[15,-18],[19,-13],[17,-8],[12,-6],[5,-8],[4,-14]])
  ctx.restore()

  paw(ctx, -12+gait.rear, gait.rearLift, false)
  paw(ctx, 10+gait.front, gait.frontLift, false)

  ctx.translate(0, -gait.bob)
  ear(ctx, 12, -44)
  ear(ctx, -9, -45)
  polygon(ctx, INK, [[-12,-35],[-7,-41],[2,-43],[12,-42],[19,-38],[22,-32],
    [27,-28],[27,-23],[22,-18],[13,-15],[2,-15],[-7,-19],[-12,-24]])
  polygon(ctx, FUR, [[-10,-34],[-6,-39],[2,-41],[12,-40],[17,-37],[20,-31],
    [25,-27],[25,-24],[21,-20],[13,-17],[2,-17],[-6,-21],[-10,-25]])
  polygon(ctx, LIGHT, [[-8,-33],[-5,-37],[3,-39],[10,-38],[13,-35],
    [4,-36],[-3,-33],[-6,-29]])
  polygon(ctx, CREAM, [[-4,-26],[1,-29],[6,-29],[10,-26],[15,-30],[20,-30],
    [25,-26],[25,-24],[21,-20],[13,-17],[3,-17],[-4,-21]])
  rect(ctx, '#efa67f', 0, -25, 4, 2)
  rect(ctx, INK, 7, -33, 3, 4)
  rect(ctx, '#fff0cf', 7, -33, 1, 1)
  rect(ctx, INK, 21, -29, 5, 3)
  rect(ctx, INK, 20, -25, 1, 2)
  rect(ctx, INK, 16, -23, 4, 1)

  polygon(ctx, INK, [[2,-20],[5,-18],[-7,-6],[-10,-7]])
  polygon(ctx, '#a87c59', [[2,-19],[3,-18],[-7,-8],[-8,-8]])
  polygon(ctx, INK, [[-20,-18],[-7,-19],[-3,-15],[-3,-8],[-7,-5],[-19,-6],[-22,-9]])
  polygon(ctx, '#376963', [[-19,-16],[-8,-17],[-5,-14],[-5,-9],[-8,-7],[-18,-8],[-20,-10]])
  polygon(ctx, '#72a597', [[-19,-16],[-8,-17],[-5,-14],[-7,-12],[-15,-12],[-20,-14]])
  rect(ctx, '#f1d493', -13, -13, 4, 4)
  rect(ctx, '#6a5140', -12, -12, 2, 2)

  if (carrying) letter(ctx)
  ctx.restore()
}
