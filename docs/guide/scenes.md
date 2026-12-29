# 场景库

<script setup>
import SceneGuide from '../.vitepress/theme/SceneGuide.vue'
</script>

点一个卫星，换个任务。先用固定样张和模拟读数试玩，再复制当前步骤给你的 AI。网页不会访问真实相机、日历或硬件。朗读依赖浏览器提供的本地语音，没有可用语音时看字幕。

<SceneGuide />

## 让 AI 接手

[安装并连接脊髓](./quickstart#install-and-discover)后，助手可以取回 PNG、读取倾角或生成自己的虚拟画面。本机链接会向 MCP 请求图片，核对内容摘要后才显示成功。虚拟器官不会加入真实设备清单。

| 发给助手 | MCP 返回什么 |
| --- | --- |
| 给我看看第二张虚拟便签 | `virtual_camera(subject="note", step=1)` 返回一张合成照片 |
| 小屏向右倾斜了多少 | `virtual_sensor(step=1)` 返回 24° 的示例读数 |
| 帮我画一个空心方框 | `virtual_display(board="lcd147", rectangles=[[80,6,160,160,true],[90,16,140,140,false]])` 返回黑白预览 |
| 换成冰美式，再扫一次 | `virtual_scene(scene="price", step=1, lang="zh")` 查价并展示提醒。第 2 步识别结果相同，跳过提醒 |

每个场景有三步，编号从 0 开始。样张的内容已知，演示不做视觉识别。画稿坐标从左上角开始，按 `[横坐标, 纵坐标, 宽, 高, 是否涂黑]` 叠加矩形。屏幕可选 `lcd147`（320 × 172）或 `ee05`（800 × 480）。它只预览像素。需要编译的应用见[个人应用](../apps/ownership)。
