export function selection(a, b) {
  return {x: Math.min(a.x, b.x), y: Math.min(a.y, b.y),
    w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y)}
}

export function captureRegions(frame, regions) {
  return regions.map(({x, y, w, h}) => {
    const image = document.createElement('canvas')
    image.width = w
    image.height = h
    image.getContext('2d').drawImage(frame, x, y, w, h, 0, 0, w, h)
    return image.toDataURL('image/png')
  })
}

export function drawAdjacentViewports(frame, displays) {
  const width = frame.width / displays.length
  displays.forEach((display, index) => {
    const {canvas} = display
    const height = Math.round(width * canvas.height / canvas.width)
    display.imageSmoothingEnabled = false
    display.drawImage(frame, index * width, frame.height - height, width, height,
      0, 0, canvas.width, canvas.height)
  })
}
