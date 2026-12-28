// Artwork source. From the VitePress dev homepage console, run
// (await import('/.vitepress/theme/neural-field.js')).downloadArt(false)
// Repeat with true for abyss.webp. Only the resulting WebP files ship.
export function downloadArt(abyss) {
  const canvas = document.createElement('canvas')
  canvas.width = 1520
  canvas.height = 1360
  paintField(canvas, abyss)
  const a = document.createElement('a')
  a.download = abyss ? 'abyss.webp' : 'galaxy.webp'
  a.href = canvas.toDataURL('image/webp', 0.96)
  a.click()
}

// Static fibres are painted once per theme. SVG carries the moving pulses.
export function paintField(canvas, abyss) {
  const ctx = canvas.getContext('2d')
  let seed = 12345
  const rand = () => (seed = (seed * 16807) % 2147483647) / 2147483647
  const noise = () => rand() + rand() + rand() - 1.5
  const cyan = abyss ? '#79ffbf' : '#64ebff'
  const blue = abyss ? '#27bd94' : '#478afa'
  const violet = abyss ? '#eac07a' : '#b08aff'
  ctx.setTransform(2, 0, 0, 2, 0, 0)
  ctx.clearRect(0, 0, 760, 680)
  ctx.globalCompositeOperation = 'lighter'
  function dot(x, y, r, color, opacity) {
    ctx.globalAlpha = opacity
    ctx.fillStyle = color
    ctx.beginPath()
    ctx.arc(x, y, r, 0, 7)
    ctx.fill()
  }
  function glow(x, y, r, color, opacity) {
    const grad = ctx.createRadialGradient(x, y, 0, x, y, r)
    grad.addColorStop(0, color)
    grad.addColorStop(1, color + '00')
    dot(x, y, r, grad, opacity)
  }
  function stroke(path, c, width, alpha) {
    ctx.strokeStyle = c
    ctx.lineWidth = width
    ctx.globalAlpha = alpha
    ctx.stroke(path)
  }
  ctx.translate(380, 306)
  for (const side of [-1, 1]) {
    ctx.save()
    ctx.scale(side, 1)
    const hue = side < 0 ? cyan : violet
    glow(72, -15, 180, hue, 0.15)
    // Frontal projection. Sample curved cortical folds to make luminous bundles.
    const rim =
      'M4 -82 C3 -125 47 -132 66 -113 C88 -120 111 -101 113 -87 Q144 -81 145 -45 C169 -29 167 8 151 23 Q159 54 126 66 C118 94 83 98 68 86 C50 104 15 92 10 67 Q-1 9 4 -82Z'
    const folds = [
      rim,
      'M66 -113 Q76 -85 44 -80 T18 -49 Q21 -32 39 -39 T70 -30',
      'M113 -87 C96 -72 72 -86 73 -62 S104 -31 118 -58 Q124 -74 145 -45',
      'M151 23 C113 25 104 -6 123 -22 S154 -29 144 -7',
      'M126 66 Q104 68 105 45 T79 15 C44 11 35 -17 51 -20',
      'M68 86 C61 56 87 61 88 44 Q87 28 64 34 T33 22 Q28 4 11 9',
      'M20 79 Q46 84 45 62 T28 51',
      'M103 1 C80 -4 93 -29 75 -19 Q64 -9 77 1',
      'M57 -102 Q30 -106 24 -85',
      'M95 86 Q90 72 97 66',
    ]
    const shape = new Path2D(rim)
    ctx.save()
    ctx.clip(shape)
    const cells = []
    for (let i = 0; i < 1250; i++) {
      const x = rand() * 166,
        y = rand() * 226 - 127
      const near = cells.filter((p) => (p[0] - x) ** 2 + (p[1] - y) ** 2 < 230)
      for (const [a, b] of near.slice(0, 4)) {
        const edge = new Path2D()
        edge.moveTo(a, b)
        edge.lineTo(x, y)
        stroke(edge, rand() < 0.7 ? hue : blue, 0.55, 0.2)
      }
      cells.push([x, y])
      dot(x, y, rand() * 1.2, hue, 0.76)
      if (rand() < 0.045) glow(x, y, 9, hue, 0.55)
    }
    ctx.restore()
    for (const [i, d] of folds.entries()) {
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path')
      path.setAttribute('d', d)
      const length = path.getTotalLength()
      for (let j = 0; j < 12; j++) {
        const fibre = new Path2D()
        const shift = noise() * 10
        for (let l = 0; l < length; l += 2) {
          const p = path.getPointAtLength(l)
          const x = p.x + shift + Math.sin(l / 12 + j) * 2,
            y = p.y + noise() * 1.4 + Math.cos(l / 17 + j) * 3
          fibre.lineTo(x, y)
          dot(
            x + noise() * 7,
            y + noise() * 8,
            rand() ** 3 * 1.45 + 0.17,
            j % 3 ? hue : '#ecffff',
            rand() * 0.78,
          )
        }
        stroke(fibre, j % 3 ? hue : blue, i ? 0.52 : 0.72, i ? 0.25 : 0.46)
      }
    }
    for (let j = 0; j < 112; j++) {
      const x = rand() * 126,
        y = rand() * 68 - 18
      const path = new Path2D()
      path.moveTo(x, y)
      const tail = rand() * 110 + 120
      path.bezierCurveTo(x + noise() * 38, 88, noise() * 46, 64, rand() * 14, tail)
      stroke(path, j % 3 ? hue : blue, rand() * 0.93, 0.26)
    }
    if (abyss) {
      // Tapered tentacles below the two hemispheres.
      for (const [index, d] of [
        'M15 53 C18 190 200 60 208 147 C215 199 145 179 168 148 Q181 138 185 154',
        'M61 64 C35 127 159 65 190 89 S252 143 268 98 Q268 79 250 90',
        'M15 65 C8 147 136 118 112 226 C93 290 38 251 70 226 Q86 218 84 238',
        'M31 62 C24 157 154 134 137 182 S126 249 169 259',
        'M9 49 C16 133 67 168 32 219 S66 273 49 305',
      ].entries()) {
        const path = document.createElementNS('http://www.w3.org/2000/svg', 'path')
        path.setAttribute('d', d)
        const len = path.getTotalLength()
        for (let i = 0; i < len; i += 0.85) {
          const { x, y } = path.getPointAtLength(i)
          const next = path.getPointAtLength(i + 1)
          const angle = Math.atan2(next.y - y, next.x - x)
          const radius = 1 + 10 * (1 - i / len)
          dot(x, y, radius, blue, 0.013)
          for (const k of [-1, 0.5, 1]) {
            const px = x - Math.sin(angle) * radius * k,
              py = y + Math.cos(angle) * radius * k
            dot(px, py, 0.78, cyan, k === 1 ? 0.65 : 0.28)
            if (i % 10 < 1 && k === 0.5) dot(px, py, radius * 0.24, index % 2 ? cyan : violet, 0.72)
          }
        }
      }
    }
    for (let i = 0; i < (abyss ? 0 : 18); i++) {
      const y = 93 + i * 7
      const arm = new Path2D()
      arm.moveTo(0, y)
      const x = 91 * (1 - i / 19) + rand() * 20,
        tip = y + rand() * 50
      arm.bezierCurveTo(25, y - 9, x * 0.52, y + 19, x, tip)
      stroke(arm, hue, 1, 0.34)
      dot(x, tip, 1, hue, 0.5)
      glow(5, y, 8, hue, 0.42)
    }
    ctx.restore()
  }
}
