# Examples

<script setup>
import SceneGuide from '../../.vitepress/theme/SceneGuide.vue'
</script>

Pick a satellite, try a task and copy the current step for your assistant. The demo uses fixed images and sample readings. It leaves your camera, calendar and devices alone. Listen uses a local browser voice when available. Captions work without one.

<SceneGuide english />

## Bring in your AI

[Connect your assistant](./quickstart#install-and-discover) to retrieve PNG images, read tilt values and draw on a virtual display. The local preview checks each image against its MCP receipt. Simulated devices stay out of the physical inventory.

| Ask your assistant | MCP result |
| --- | --- |
| Show me the second virtual note | `virtual_camera(subject="note", step=1)` returns a synthetic photo |
| How far did the virtual screen tilt? | `virtual_sensor(step=1)` returns a sample roll of 24° |
| Draw a hollow square | `virtual_display(board="lcd147", rectangles=[[80,6,160,160,true],[90,16,140,140,false]])` returns a monochrome preview |
| Swap in an Americano, then scan again | `virtual_scene(scene="price", step=1)` looks up the price and shows an alert. Step 2 skips the repeat alert |

Each scene has three steps starting at 0. Sample identities are known in advance. The demo does no visual recognition. A drawing stacks rectangles in `[x, y, width, height, black]` order from the top left of a white screen. Choose `lcd147` (320 × 172) or `ee05` (800 × 480). To compile and install an app, see [personal apps](../apps/ownership).
