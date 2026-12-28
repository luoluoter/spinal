# Spinal 客户端

手机可以通过 USB 管理器官，也能作为器官接入脊髓。地图上的 Pi 大脑可以调用器官、生成 EE05 和 LCD147 画稿并在本机编译。

[使用指南](../../docs/guide/mobile.md) · [代码索引](../../docs/contribute/codebase.md#mobile) · [试点与验收](../../docs/reference/delivery-plan.md#current)

## macOS 神经地图

打开 DMG，把 Spinal 拖到「应用程序」。先看右上角的连接状态。

| 看到什么 | 下一步 |
| --- | --- |
| 已连接脊髓 | 点中心节点查看服务来源。App 优先复用本机登记且通过核验的服务。退出 App 不会停止外部服务。 |
| 离线体验 | 点「启动本机脊髓」。首次启动会创建海马体。以后同一机体可随 App 启停，在中心节点可以关闭自动启动。只想试玩时，直接点「虚拟屏幕 → 爱心」。 |
| 登记不匹配或恢复待激活 | 按[安装指南](../../skills/spinal-install/SKILL.md)核对机体与端口。独立机体使用相同的 `SPINAL_PROFILE_DIR`。App 不会通过更换端口绕过冲突。 |

### 在地图上操作

- **试连接**。虚拟屏幕联机时调用 `first_signal` 并校验返回图像，离线时明确标记本地预览。地图总数包含软件适配器。
- **用器官**。点「显示 → EE05 → 读取屏幕状态」，在详情中核对回执。器官支持的动作由连接状态和能力决定。相机、录音、图片发送各自需要用户发起。
- **装应用**。在「应用星系」选择源码候选，带回地图并拖到匹配器官。也可以直接点器官的「读取槽位与发布包」。选择本机签名包，或从已登记的发布源获取、导入 `.spinalapp`。核对目标与版本后确认安装。可以启停应用，回执不明时刷新状态。桌面端通过 MCP 操作板载应用，未接入安卓的 USB 固件烧录器。
- **用 Pi**。「Pi 大脑 → 本机清单」直接读本机。要使用模型，点「连接模型」登录 Codex 或配置智谱 Coding Plan 等服务，凭据保存在 macOS 钥匙串。规划时发送指令与匿名化的能力、包目录，建议本地映射回真实器官。Pi 给出的操作建议在器官详情中执行。画稿模式会把当前画稿交给模型，本机编译并预览 EE05 或 LCD147 作品。EE05 画稿可在原位签名部署，LCD147 画稿目前支持导出源码和未签名 ELF。
- **导航**。滚轮缩放，拖动画布。Esc 返回，⌘0 归位，⌘K 搜索，⌘R 刷新。右上角切换星系和克苏鲁风格。

### 在 Mac 上给 EE05 做一个应用

「Pi 大脑 → EE05 画稿 → 生成画稿」或「从模板开始」，在预览旁点「编辑画稿」可手改。点「部署到」读取目标。仅月历槽和今日大字日历槽可承载此画稿。优先选择空槽，已有应用时手动选定要替换的槽。注意原应用会被覆盖，设备不提供画稿撤销功能。

| 设备回报 | 你要做什么 |
| --- | --- |
| 同主 | 点「部署并运行」。Mac 自动签名、验签入库、停止当前应用、安装并读回运行状态。 |
| 首次认主 | 选择认主后核对 EE05 上的八位码，长按中键两秒。以后这份本机身份可直接部署。 |
| 其他主人 | 选择单次安装，核对八位码并长按中键两秒，原主人保留。 |
| 没有主人标记 | 通过 USB 直连或已更新的 USB 网关。源码版 0.5.36-rc1 已支持认主。使用试点发布源的旧基座按「检查基座更新」逐版升级至 0.5.36。设备通过可用的 Wi-Fi 获取官方更新，每次升级单独确认。 |

左右键可取消实体确认。取消、失去连接或写入异常后请重新读取槽位，如有需要手动恢复原应用。Mac 和安卓的本机身份各自独立。换机前请备份海马体及单独登记的外部主人密钥。使用外部脊髓时需同步升级对应服务和网关。

### 构建与验证

使用 Flutter、Xcode 和 uv，在当前目录执行。内置服务源码来自已提交的 Git 版本，使用脊髓运行时的同一套文件清单。构建机要能运行两种架构的解释器，Apple Silicon 上的 Intel 验证使用 Rosetta。探针使用隔离机体并关闭设备扫描。镜像采用本地临时签名，未做 Developer ID 签名或公证。输出目录和镜像须使用新路径。

```sh
flutter clean
flutter pub get
python3 tool/bundle_canvas.py
flutter analyze
flutter test
flutter build macos --release --no-pub --build-name=0.3.13 --build-number=63
app=build/macos/Build/Products/Release/Spinal.app
python3 -B tool/macos/bundle_runtime.py build/SpinalRuntime
python3 -B tool/macos/bundle_runtime.py build/SpinalRuntime --embed "$app"
python3 -B tool/macos/probe_runtime.py "$app/Contents/Resources/SpinalRuntime"
uv run --script tool/macos/package.py "$app" build/Spinal.dmg
```

## 空手机试玩

已安装 Body 的手机可以并排安装[独立试玩包](docs/distribution.md#preview)，桌面名称为「Spinal 试玩」。两边的设置和草稿各自保存。

打开 Android App，点「这台手机 → LCD147 试玩」。在地图上点「换配色」「换表情」观察画面和本机编译结果，点「还原」恢复示例。无需设备、账号、网络或中继。试玩只用内存中的示例，不修改已有草稿，也不写入器官。

接上 LCD147 后，在对应器官节点打开「光栅工坊」编辑自己的画稿。安装前先看[时停槽覆盖范围与恢复条件](../../docs/guide/mobile.md#panel)。

## 从哪里改

| 任务 | 实现 | 工程说明 |
| --- | --- | --- |
| 地图和设备接入 | `lib/shell/`、`lib/map/`、`lib/devices/`、`lib/phone/`、`lib/preview/` | [手机器官、USB 与固件维护](docs/devices.md) |
| 海马体 | `lib/memory/`、`HippocampusBridge.kt` | [扫码、选择与冲突处理](../../docs/guide/mobile.md#memory) |
| Pi、MCP 和模型 | `lib/brain/`、`lib/models/`、`tool/pi/` | [内置运行时与模型接入](docs/pi.md) |
| 开发与编译 | `lib/workshop/`、`lib/compiler/` | [本机编译与离线验证](docs/workshop.md) |
| 认主、签名和更新 | `lib/shared/app_update.dart`、`android/`、`tool/` | [签发与分发](docs/distribution.md) |

## 本地验证

从本目录运行以下命令。版本和构建号由 [pubspec.yaml](pubspec.yaml) 定义。

```sh
python3 tool/bundle_canvas.py
flutter pub get
flutter analyze
flutter test
dart tool/verify_ee05.dart /tmp/ink
```

测试覆盖模块依赖、两套地图主题、模拟设备、额度解析、授权与编译。用真实设备验收时，按[交付清单](../../docs/reference/delivery-plan.md#current)记录真机回执和实际效果。
