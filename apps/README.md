# Spinal 官方应用源码

用户自己的项目留在海马体的 `app-projects/`。要定制这里的应用，先让 Agent [创建个人副本](../docs/apps/ownership.md)。新增公开项目时同步更新[源码清单](projects.json)。

持续响应触摸、音频或画面的任务，可先看[板载 ELF App 开发指南](../port/ELF-APPS.md)，决定哪些工作留在板端。

| 应用 | 只有 Mac 能开始吗 | 实际需要 | 用户可以怎么说 |
|---|---|---|---|
| [智能音箱](../skills/voice-speaker/SKILL.md) | **可以，用 Mac 内置麦克风和扬声器** | Apple Silicon、macOS 26+、Apple 简体中文转写模型、正在运行的本地 Ollama 和 `qwen3.5:4b-mlx`；当前从源码构建还需要 Swift SDK，首次监听要授权麦克风 | 「在这台 Mac 上打开 Body 智能音箱」 |
| [水獭邮局](pet/README.md) | **可以，先用浏览器版** | 本机脊髓和浏览器；在 LCD147 上出画、用 EE05 收摘要时，再接对应器官。LCD147 的语音互动另外需要转写与对话后端 | 「启动水獭邮局」 |
| [LCD147 触摸鼠标](lcd-pointer/README.md) | 需要 LCD147 | Mac、辅助功能授权、脊髓能解析的 LCD147 远端所有者；部署前核对 App 能解析实际连接所有者 | 「打开 LCD147 触摸鼠标」 |
| [LCD147 板载蓝牙鼠标](lcd-pointer/README.md#板载蓝牙鼠标-10) | 需要 LCD147 | LCD147 鼠标固件、支持 BLE HID 的电脑。支持触摸板、空中鼠标和屏幕灵敏度滑轨 | 「打开 LCD147 蓝牙鼠标」 |
| [LCD147 触摸扳机](lcd-touch-trigger/README.md) | 需要 LCD147 | 独立游戏输入 App，需启用开发构建及 BLE HID 主机 | 「打开 LCD147 触摸扳机」 |
| [LCD147 七彩声谱](spectrum/README.md) | 需要 LCD147 | 主机画布模式或板载运行时 | 「打开七彩声谱」 |
| [时停](time-stop/README.md) | 需要 LCD147 | 支持 App ID 7 的 LCD147 底座、应用包 | 「打开时停」 |
| [EE05 月历](ee05-calendar/README.md) | 需要 EE05 | 支持画布 ABI 的 EE05 固件和日历 ELF | 「打开墨水屏月历」 |
| [EE05 壁纸](ee05-wallpaper/README.md) | 需要 EE05 | EE05 固件 0.5.2+、壁纸 ELF 和脊髓 MCP | 「把这张图存到墨水屏的第 2 个壁纸槽」 |
| [Mac 脑层电子书](ee05-reader/README.md#mac-脑层阅读器) | **可以，先读样章或打开 TXT** | Mac 上运行阅读器，使用已接入脊髓的 EE05 时可同步翻页 | 「打开电子书，把这一页同步到墨水屏」 |
| [EE05 电子书阅读器](ee05-reader/README.md) | 需要 EE05 | EE05 固件 0.5.5+、阅读器 ELF、用于导入的脊髓和 UTF‑8 文本 | 「把这个 TXT 导入 EE05 阅读器」 |
| [LCD147 五子棋](gomoku/README.md) | 模拟验收可以，真机触屏需要 LCD147 | LCD147 和 USB 或 TCP 会话；宿主运行棋力逻辑 | 「在 LCD147 上打开五子棋」 |
| [触摸看图](imgview/README.md) | 可在模拟器跑，实体画面需要 LCD147 | 图片、浏览器控制台和 LCD147 USB，或已启动的模拟器 | 「把这张图显示到 LCD147」 |
| [图传 App](camera-preview/README.md) | 需要相机和 LCD147 | USB 转发或板对板 Wi-Fi，LCD147 板载解码 | 「把 XIAO Cam 实时画面投到 LCD147」 |
| [对象检测 App](yolo-preview/README.md) | 需要相机和 LCD147 | GPU 推理宿主、YOLO 权重和图传取景器 | 「打开对象检测」 |
| [GLM 用量看板](glm-usage/README.md) | 可查看本地看板 | 刷屏需要 EE05 和脊髓 MCP | 「把用量看板刷到 EE05」 |
| [EE05 电子价签](price-tag/README.md) | 需要 EE05 | 已接入脊髓的 AI harness、EE05 和已登记的设备网关 | 「把冰美式改成 ¥15.90」 |
| [墨水屏图像处理](manga-paper/README.md) | 需要外设和推理环境 | 相机、EE05、运行 ComfyUI 和 SDXL 的宿主 | 「拍一张照片，处理后显示到墨水屏」 |

硬件自检和 LCD147 语音采集是维护与验证入口，分别用于读取设备事件和校验麦克风、分段及转写。 [硬件自检](hwcheck/README.md) · [语音采集](ear/README.md)

这些话术是已安装相应 Skill 后的入口。智能音箱只需要一台 Mac 作为硬件，当前首次安装仍需准备软件和系统权限。 [智能音箱 Skill](../skills/voice-speaker/SKILL.md) · [水獭邮局](pet/README.md) · [触摸鼠标](lcd-pointer/README.md) · [应用 Skill](../skills/spinal-apps/SKILL.md)

## 应用扩展边界

```mermaid
flowchart LR
    H["AI harness"] --> A["App Skill / App 进程"]
    H --> K["通用 Skill"]
    K --> M
    A -->|发现 / 调用| M["共享 Body MCP"]
    A -->|连续输入| S["设备所有者的信号流"]
    M --> D["器官登记、路由、共享资源协调"]
    S --> D
    D --> G["本机或网关适配器"]
    G --> O["器官"]
```

| 组件 | 拥有的职责 | 已知运行条件 |
|---|---|---|
| App | 用户意图、流程、界面、应用状态和验收 | 按应用声明平台、权限、依赖和启停方式 |
| 脊髓 | 登记、发现、调用、资源占用与信号订阅 | 一个机体复用共享 MCP，实时流由当前设备所有者服务 |
| 神经节 / 适配器 | 转换请求及设备协议、报告实际结果 | 依赖实际部署位置、连接、鉴权和设备固件 |

新增应用只用已有能力时，改动应停留在应用目录、Skill 和目录索引。应用内部不写入脊髓路由表、不在同一物理设备旁另开串口所有者，也不在应用里固化宿主地址。需要新增共享能力时按 [器官能力契约](../spinal-cord/CAPABILITY-CONTRACT.md) 验证，保持原调用方可用。

水獭邮局和触摸鼠标有历史集成。当前服务入口仍直接装载水獭网页与触控板视图，已有的挂载方式可继续运行。电子价签通过 Skill 调用共享 MCP。触摸鼠标的连续控制保留在信号流路径，鼠标事件不逐帧通过 Agent。

## 墨水屏刷新

- 设备无法确认旧画面时全刷一次。切换页面可以重绘整帧，再由面板用已确认的旧图快刷。低频更新的价签和看板可沿用全刷。
- 同一页面内的小变化优先快刷，例如列表高亮、进度更新和页码。连续输入时保留最新状态，等当前刷新完成再更新。刷新完成以屏幕返回的票据为准。
- 对支持快刷的 EE05，可用 MCP `ee05_display(refresh_mode="fast")` 请求。由固件根据已确认的旧图驱动屏幕，旧图不可用时自动回到全刷。阅读等连续场景可以提供手动清残影入口。

EE05 0.5.9 的应用列表和设备管理页采用此策略。进入页面重绘整帧，移动高亮只提交变动区域，两种情况均优先快刷。墨水屏 App 接入时按自己的面板和实际变化范围验收速度与残影。 [阅读器快刷实测](ee05-reader/README.md#阅读快刷实测)
