export function treeFlow(layout, width, height) {
  if (layout === 'horizontal' || (layout === 'auto' && width > 940 && width > height)) return 'wide'
  return width < 640 ? 'tall' : 'down'
}

// Rows within one branch follow the verification DAG. Adjacent leaves share
// a tier up to the available width. Each row takes its order from the data.
function tiers(nodes, columns) {
  const waiting = new Set(nodes.map((n) => n.id))
  const rows = []
  while (waiting.size) {
    const ready = nodes.filter((n) => waiting.has(n.id) && n.from.every((id) => !waiting.has(id)))
    if (!ready.length) throw new Error('Unreachable roadmap milestone')
    for (let i = 0; i < ready.length; i += columns) rows.push(ready.slice(i, i + columns))
    for (const n of ready) waiting.delete(n.id)
  }
  return rows
}

// Work in logical depth and lane coordinates, then transpose the same
// arrangement for left-to-right reading. The six lanes let each top-level
// branch grow independently. On phones the branches share three lanes.
function arrange(nodes, compact) {
  const slots = new Map()
  let last = 0
  function put(row, depth, center, pitch = 164) {
    row.forEach(({ id }, i) => {
      slots.set(id, { depth, lane: center + (i - (row.length - 1) / 2) * pitch })
      last = Math.max(last, depth)
    })
  }
  function place(parent, start, center, columns, pitch) {
    const rows = tiers(
      nodes.filter((n) => n.parent === parent),
      columns,
    )
    rows.forEach((row, i) => put(row, start + i, center, pitch))
    return start + rows.length
  }
  put(
    nodes.filter((n) => !n.from.length),
    0,
    500,
  )
  put(
    nodes.filter((n) => n.from.includes('spinal')),
    1,
    500,
    compact ? 305 : 328,
  )
  const coreEnd = place('core', 2, compact ? 500 : 172, 2, compact ? 380 : 164)
  const gatewayEnd = place('ganglia', compact ? coreEnd : 2, 500, 2, compact ? 380 : 164)
  const organsEnd = place('organs', compact ? gatewayEnd : 2, compact ? 500 : 828, 2, compact ? 366 : 164)
  const devicesStart = Math.max(gatewayEnd, organsEnd)
  const devicesEnd = place('regular', devicesStart, compact ? 500 : 580, 3, compact ? 303 : 164)
  const afterDevices = nodes.some((n) => n.parent === 'regular')
  const specialStart = afterDevices ? devicesEnd : organsEnd
  const specialEnd = place(
    'special',
    specialStart,
    compact ? 500 : afterDevices ? 735 : 828,
    2,
    compact ? 366 : afterDevices ? 274 : 164,
  )
  const piEnd = place('pi', specialEnd, compact ? 500 : 580, 3, compact ? 303 : 164)
  place('ros2', piEnd, compact ? 500 : 610, 3, compact ? 303 : 193)
  return { slots, count: last + 1, devicesStart }
}

export function treeLayout(nodes) {
  const full = arrange(nodes, false)
  const phone = arrange(nodes, true)
  const positions = new Map()
  // Keep a short tree together when a user folds several branches.
  const fraction = (depth, count) => (depth - (count - 1) / 2) / Math.max(3.4, count - 1)
  for (const { id } of nodes) {
    const { depth, lane } = full.slots.get(id)
    const small = phone.slots.get(id)
    const ratio = fraction(depth, full.count)
    positions.set(id, {
      wide: [500 + 826 * ratio, lane - 21],
      down: [lane, 482 + 828 * ratio],
      tall: [small.lane, 482 + 852 * fraction(small.depth, phone.count)],
      depth,
      compactDepth: small.depth,
      secondRow: depth > full.devicesStart,
    })
  }
  return { positions, rows: full.count, compactRows: phone.count }
}

// A long edge follows a reserved gutter around intervening siblings. Each
// branch still starts and ends on its own nodes, including highlighted paths.
export function branch(source, target, flow) {
  const wide = flow === 'wide'
  const compact = flow === 'tall'
  const [x, y] = source[flow]
  const [u, v] = target[flow]
  const start = `M${x},${y}`
  const end = `${u},${v}`
  const [s, t, a, b] = wide ? [y, x, v, u] : [x, y, u, v]
  const point = (lane, depth) => (wide ? `${depth},${lane}` : `${lane},${depth}`)
  const distance = compact ? target.compactDepth - source.compactDepth : target.depth - source.depth
  const step = (b - t) / distance
  if (distance === 1) {
    if (!wide && !source.from.length && s !== a) {
      return `${start} C${point(s + (a - s) * 0.83, t)} ${point(a, t + step * 0.25)} ${end}`
    }
    return `${start} C${point(s, t + step * 0.64)} ${point(a, b - step * 0.35)} ${end}`
  }

  // Horizontal labels occupy the space below a hub. Run the long links
  // between the label and the next hub, rather than through the label.
  let rail = s
  if (wide && (source.id === 'core' || source.id === 'ganglia')) rail += 22
  if (compact && source.id === 'ganglia' && distance > 2) rail = 15
  if (compact && (source.id === 'organs' || source.id === 'special' || source.id === 'ros2')) rail = 985
  const bend = b - step * (wide ? 0.46 : 0.31)
  let path = start
  if (source.id === 'regular' && target.secondRow) {
    rail = compact ? 15 : 335
    const fork = bend - step
    path += ` L${point(s, fork - step * 0.2)} Q${point(s, fork)} ${point(s - 28, fork)} L${point(rail + 28, fork)} Q${point(rail, fork)} ${point(rail, fork + step * 0.2)}`
  } else if (rail !== s) {
    const turn = t + step * 0.69
    path += ` C${point(s, turn)} ${point(rail, turn - step * 0.28)} ${point(rail, turn)}`
  }
  const radius = Math.min(Math.abs(a - rail) * 0.4, 32)
  const sign = Math.sign(a - rail)
  return (
    path +
    ` L${point(rail, bend - step * 0.24)} Q${point(rail, bend)} ${point(rail + sign * radius, bend)} L${point(a - sign * radius, bend)} Q${point(a, bend)} ${end}`
  )
}
