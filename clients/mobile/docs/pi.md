# Pi 内核与模型接入

[返回手机工程](../README.md) · [当前操作指南](../../../docs/guide/mobile.md)

命令默认从 `clients/mobile/` 执行。

当前试点已内置 Pi。使用 GLM Coding Plan 不需要另外安装 Termux。先看[内置运行时](#runtime)。

## 独立 Pi 大脑

神经地图根节点 `pi-brain` 属于特异大脑器官，使用模型与登录、交给 Pi、脊髓 MCP、开发应用、应用部署五个卫星节点。详见[手机指南](../../../docs/guide/mobile.md#pi-brain)和[器官自治路线图](../../../docs/reference/roadmap.md#brain)。

```mermaid
graph LR
  Pi[Pi Agent Core] --> Gate[手机核对目标与权限]
  Gate -->|现有槽位| USB[EE05 和 LCD147 USB]
  Gate -->|EE05 与 LCD147 静态应用| Compiler[本机编译与部署预览]
  Gate -->|Streamable HTTP| MCP[脊髓 MCP]
  MCP -->|发现并复核| Cap[已声明能力]
  MCP -->|预检与确认| Install[已签名应用安装]
```

本地运行脊髓后，执行 `dart run tool/probe_brain.dart` 检查只读发现。手机跨设备连接需要可访问且已保护的 HTTPS 端点，默认本机 8767 仅监听回环地址。当前客户端只处理脊髓的 JSON 响应，不支持需要额外登录的网关。激活或安装完成前不向模型反馈执行成功，结果直接显示给用户。

<a id="runtime"></a>

## 内置 GLM Coding Plan

神经地图 → Pi 大脑 → 模型与登录 → 智谱 Coding Plan（国内）或 Z.AI Coding Plan（国际）。填对应套餐 Key 并保存。旧 Termux 凭证不迁移，App 不请求外部命令权限。Android Keystore 分区加密保存，移除配置会删除本机密钥。保存时只检查内置 Pi 能否启动，首次生成才向所选服务发请求。失败不会转普通 API。

Gradle 的 preparePi 使用 Python 3.9+（含 lzma）与 curl，在 macOS 和 Linux 上都可运行。首次构建需联网。脚本按 `tool/pi/android.lock.json` 验证 `build/pi-cache` 内的每个包，只在下载成功且 SHA-256 匹配后替换旧缓存。

当前使用 Termux 的 arm64 Node.js `24.24.0-1` 和 OpenSSL `4.1.1`。Termux 会移除旧包。更新时从 aarch64 软件包索引核对版本、URL 和摘要，检查 Node 依赖的动态库名称，同步修改 `tool/pi/android.py` 的映射。在全新源码副本里运行 `python3 tool/pi/android.py` 验证下载与打包。构建后执行 `python3 tool/pi/check_apk.py build/app/outputs/flutter-apk/app-debug.apk` 核对最终 APK。

APK 还包含官方 Pi 1.10.0 CLI 的 npm bundle，首次使用解包到私有 noBackupFilesDir。升级 Pi CLI 时须同步调整 PiCli.kt 中的版本目录。当前支持 arm64-v8a 试点渠道。

```mermaid
graph LR
  Map[大脑或工坊] --> Core[Pi Agent Core]
  Core --> Kotlin[InkModel 和 PiCli]
  Store[Android Keystore] --> Kotlin
  Kotlin -->|固定参数与标准输入| Process[APK 自带 Node 和 Pi CLI]
  Process -->|zai-coding-cn 或 zai| Plan[Coding Plan]
```

CLI 关闭工具、扩展、MCP 和会话保存。设备动作仍交回 Body 进行授权和执行。验收时在未安装 Termux 的安卓手机上保存套餐 Key，生成一个 EE05 静态画稿，再切换账号并验证两个地区相互隔离。用户只需在手机输入自己的 Key。

## ChatGPT 登录

神经地图 → Pi 大脑 → 模型与登录 → ChatGPT · Codex。系统浏览器授权后返回 App，退出登录可移除本机凭据。模型和额度由账号决定。

手机端适配 Pi 1.10 的 openai-codex 授权和 Responses 协议。登录时在本机 IPv4 回环端口 1455 等待回调，校验 state 和 PKCE，五分钟超时。浏览器不能访问回环地址或系统回收应用时需重新登录。凭证不进入 WebView，不交给 Body 服务。刷新失败、订阅受限或回复中断均不切换至按量 API。App 不提供通用终端。参考 [Pi 订阅说明](https://docs.pi.dev/latest/subscriptions)。

## 工坊与模型请求

- 智谱普通 API、OpenAI 和自定义 HTTPS Chat Completions 各自独立存储一份配置。选择普通 API 前核对计费方式，套餐失败不会自动转按量。普通接口用 Android Keystore 加密密钥，不经 Body 中继。模型会收到需求和当前 Ink 源码，错误重试时还包含前次输出和编译错误。停止等待会丢弃迟到结果，已发出的请求可能仍计费。

APK 包含 `assets/ink_pi.js`。变更内核时在 `tool/pi` 使用 Node.js 22.19+ 执行 `npm ci && npm run build && npm test`。模型输出只作为数据传递，进程间传输使用固定程序、限定模型名和标准输入。Pi CLI 不加载工具、扩展或项目上下文。每次最多两轮，最终画稿必须由 Dart 编译器校验。单次请求和编译期间禁止并发写入。安卓系统 WebView 的兼容性、模型额度及真机 USB 效果需另行验收。
