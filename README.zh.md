# Spinal · 给你的 AI 一副身体。

[English](README.md) · [代码索引](docs/contribute/codebase.md)

**「把桌上的便签念给我听。」** AI 用相机拍下便签，再用扬声器读给你听。Spinal（脊髓）通过 MCP 把相机、麦克风、扬声器和屏幕接到你的 AI 助手上。

**Spinal 0.1.0** · [下载和更新](docs/guide/download.md) · [交付范围](docs/reference/delivery-plan.md) · [路线图与验收依据](docs/reference/roadmap-notes.md)

## 先给小屏发个表情

打开 GitHub 仓库 **About** 里的文档站，点「试玩虚拟屏」。想离线玩，可以通过 **Code → Download ZIP** 下载，解压后双击 **START.html**。在简单场景里点「比心」，看到小猫亮起爱心和「模拟回执」就成功了。只需要浏览器，无需账号或设备。

打开**[场景库](docs/guide/scenes.md)**，试试让 AI 读便签、显示日程、用倾角逗小猫或换商品更新价签。网页使用示例数据。点「复制场景指令」，让助手通过本机 MCP 重放这一步。

切到**复杂场景**，选 **LCD147**，点「摇一摇掷骰子」。EE05 显示点数，Sticky 响对应的次数。点 **Sticky** 断开连线，再掷一次，只有屏幕响应。点 ⇄ 可让 EE05 在 USB 直连和无线神经节之间切换。器官都由浏览器模拟，提示音也从浏览器播放。

![复杂场景模拟 LCD147 掷出五点，脊髓通过无线神经节刷新 EE05，同时通过 USB 触发 Sticky 响铃](docs/assets/first-signal-zh.png)

## 让你的 AI 接手

在 macOS 或 Linux 上，用 Codex 等支持 MCP 的助手打开解压后的文件夹，发一句话。

> 请读取 AGENTS.md，帮我安装并连接脊髓 MCP。调用 first_signal 让虚拟屏比心，给我看结果，再告诉我能用哪些设备。

如果助手提示需要重开会话，开一个新对话说「让虚拟屏比心」。打开助手返回的预览链接，看到「已核对本机 MCP 回传画面」就成功了。画面由电脑上的脊髓服务生成，屏幕仍是虚拟的，设备清单可以为空。

设备登记和个人项目保存在源码目录外的[海马体](spinal-cord/HIPPOCAMPUS.md)。反馈问题时请勿附上海马体目录、密钥或私人录音。

<details>
<summary>自己在 macOS 或 Linux 安装</summary>

需要 Python 3 和 uv，或 Python 3.12（含 venv 和 pip）。第一次需要联网下载依赖。在源码根目录运行以下命令，接入已安装的 Codex CLI。

```sh
python3 spinal-cord/install.py --codex
```

新开一个 Codex 会话，说「让虚拟屏比心」。想先验证环境，可以单独运行 `python3 spinal-cord/install.py --check`，它会临时启动服务、校验图片，然后退出，不登记助手或扫描设备。其他助手见[安装指南](skills/spinal-install/SKILL.md)。Windows 可先离线试玩。

</details>

## 一张图看懂

```mermaid
flowchart TD
    U["你说<br/>拍张桌面的照片，显示到屏幕上"] --> A["AI · 听懂要求，安排拍照和显示"]
    A --> S["脊髓 · 找到设备，传递指令和照片"]
    S --> C["摄像头 · 拍照"]
    S --> D["屏幕 · 显示照片"]
    S -. 设备在另一台机器旁 .-> G["神经节 · 帮远处的设备接进来"]
    classDef person fill:#fff0d0,stroke:#d7b471,color:#32220f
    classDef control fill:#d9f3e7,stroke:#76ad9a,color:#143c33
    classDef device fill:#e6eefb,stroke:#9bafd0,color:#1b3155
    class U person
    class A,S control
    class C,D,G device
```

在连接图里，摄像头和屏幕这类能做事的设备叫 **器官**。要知道哪些设备接上了，让 AI「扫一遍设备，画给我看」。

## 接好设备后，再试一句

| 你手边有 | 可以对 AI 说 |
|---|---|
| 摄像头 | 纸上画一颗星，举到镜头前说「现在拍张照片给我看看」，核对新照片里有没有星星。 |
| 扬声器 | 「在扬声器上报一下现在的时间。」 |
| 屏幕 | 「把今天的三项待办显示到屏幕上。」 |

更多玩法见[应用目录](apps/README.md)。设备怎么接、每个名词是什么意思，见[架构术语与实现](spinal-cord/README.md#架构术语)。

## 自己做第一个器官应用

[给 EE05 画一只像素猫](examples/ee05_ink.md)。试着把爱心改成月牙，核对 800 × 480 预览。这个例子会编译板载应用、用临时身份签名并验签，全程不写设备。安装后的首屏效果还要在实物上核对。

在 **Releases → v0.1.0** 下载安卓 ARM64 APK、macOS 通用 DMG、源码 ZIP 和校验清单。[客户端预览](clients/mobile/README.md)与[板载固件](port/)、应用目录分别发布。接板前先看[兼容性表](docs/reference/compatibility.md)。

## 开发与维护

[手机开箱](docs/guide/mobile.md) · [框架架构](docs/reference/architecture.md) · [交付验收](docs/reference/delivery-plan.md)

| 要做的事 | 入口 |
|---|---|
| 安装脊髓 | [安装 Skill](skills/spinal-install/SKILL.md) |
| 接设备、查状态、维护固件 | [器官 Skill](skills/spinal-organs/SKILL.md) · [MCP Runbook](skills/spinal-organs/RUNBOOK.md) |
| 部署语音转写、语音合成和图像识别 | [算力器官 Skill](skills/spinal-compute/SKILL.md) |
| 开发应用 | [应用 Skill](skills/spinal-apps/SKILL.md) · [电子价签实例](apps/price-tag/README.md) · [水獭邮局 Skill](skills/otter-post/SKILL.md) |
| 接入自定义设备或服务 | [能力协议](spinal-cord/CAPABILITY-CONTRACT.md) · [参考适配器](adapters/local-inference/) |
| 维护运行时、固件和 SDK | [运行时](spinal-cord/README.md) · [设备协议](core/PROTOCOL.md) · [设备工程](port/) · [SDK](sdk/) |

[Contributing · 参与开发](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changes](CHANGELOG.md) · [Compatibility · 兼容性](docs/reference/compatibility.md)

[扩展模板](templates/README.md) · [MIT 许可](LICENSE) · [素材与第三方许可](THIRD_PARTY_NOTICES.md)

遇到问题可以按[故障模板](.github/ISSUE_TEMPLATE/bug.md)提供版本、平台、复现步骤和实际结果，并注明使用了模拟器还是真机。涉及安全问题请走[私密报告渠道](SECURITY.md)。
