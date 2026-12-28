# 代码索引与扩展路径

从[框架架构](../reference/architecture#execution)判断请求走 USB 直连还是脊髓 MCP，再按下表定位实现。以下路径从仓库根目录开始。

## 一次调用从哪里经过

<PathSketch :steps="[
  ['brain', 'Agent', 'skills'],
  ['net', '脊髓', 'runtime'],
  ['chip', '板型', 'port']
]" />

::: details 从任务定位代码和验证方法

| 要改什么 | 代码入口 | 边界与验证 |
| --- | --- | --- |
| 让电脑 Agent 学会使用设备 | `skills/spinal-install/`、`skills/spinal-organs/`、`skills/spinal-apps/` | Skill 引导发现与调用。用真实登记和本次结果判断可用性 |
| 发现、路由和执行能力 | `spinal-cord/runtime/` 下的 `server.py`、`mcp_bus.py`、`organs.py`、`capability_adapters.py` | 能力契约见 `spinal-cord/CAPABILITY-CONTRACT.md`。回归在 `spinal-cord/tests/` |
| 接入服务或远端器官 | `adapters/`、`spinal-cord/runtime/ganglion_agent.py`、`relay.py` | 优先复用适配器。跨网才部署中继，测试离线、重连及撤权 |
| 板端协议和生命周期 | `core/PROTOCOL.md`、`core/app_runtime.c`、`sdk/py/body/` | 共用协议与板型驱动分开。根目录运行 `make test` 和 `make e2e` |
| 硬件与共用固件 | `port/<板型>/`、`port/esp32/components/` | 板级引脚与按键留在对应板型。优先复用 `body_ota`、`body_cloud_ota` 和 `body_elf_slot` |
| 应用和发布 | `apps/<应用>/`、`spinal-cord/runtime/app_library.py`、`app_publish.py` | 对照 `port/ELF-APPS.md` 验证发布者、兼容标识、槽位和版本。固件走 `port/esp32/` 中的发布与升级工具 |
| 手机操作和开发 | `clients/mobile/lib/main.dart`、`clients/mobile/android/app/src/main/kotlin/org/body/body_mobile/` | Flutter 负责任务与交互，Android 负责平台能力、USB 会话和本机执行。见下表 |

:::

## 改公共接口时从哪里开始 {#runtime}

::: details 查看公共接口与测试入口

| 修改内容 | 首先检查 | 相邻实现 |
| --- | --- | --- |
| 器官索引、远端连接 | `spinal-cord/runtime/organ_contract.py` | `server.py` 与 `nerve_scan.py` 共用投影，`relay.py` 负责取回远端清单。Linux 代理仍可单文件部署 |
| 能力调用 | `capability_adapters.py` 的 `resolve` 和 `invoke` | `mcp_bus.py` 负责 MCP 参数、工作流约束和返回回执。设备身份、能力名或请求 ID 不匹配时拒绝响应 |
| 应用预检、认主和转交 | `app_library.py` 的 `preflight`、`checked_trust` 和 `same_review` | `mcp_bus.py` 负责设备读回，`app_publish.py` 负责签发。云端令牌单独管理 |
| 签名槽传输 | `port/esp32/components/body_elf_slot/body_elf_slot.c` 的 `body_elf_slot_command` | 枚举见 `core/app_runtime.h`，SDK 解码见 `sdk/py/body/client.py`。具体板型保留硬件互斥、授权与 UI |

仓库根目录下，在已安装项目服务和 MCP 依赖的 Python 环境中执行以下回归。签名夹具另需 Android release Kotlin 类、JDK 和 OpenSSL，见手机工程的 `docs/distribution.md`。

```sh
PYTHONPATH=sdk/py:spinal-cord/runtime:spinal-cord/tests python3 -m unittest discover -s spinal-cord/tests
PYTHONPATH=sdk/py python3 -m unittest discover -s tests
make test
bash tests/ee05_owner/check.sh
```

:::

## 跨平台神经地图 {#mobile}

安卓和 macOS 从同一个 Flutter 工程启动。`lib/map/neural_map.dart` 接收节点、坐标、镜头和回调，统一处理触摸、指针、键盘和点击。地图组件不读取用户资料，也不连接 USB 或 MCP。

| 界面 | 地图布局 | 数据与交互 |
| --- | --- | --- |
| 安卓手机 | `map/compact_orbit.dart` | `shell/orbit.dart` 组装器官、应用槽位和 Pi 任务 |
| macOS 桌面 | `map/wide_orbit.dart` | `desktop/local_spinal.dart` 核对机体，`atlas.dart` 按能力归类，`desktop_home.dart` 管理选择和视角 |

Mac 优先复用当前机体的脊髓。没有服务时可以在 App 内启动。桌面端构建和打包见源码中的 `clients/mobile/README.md`。

<PathSketch :steps="[
  ['brain', 'Pi 或手动', '确认操作'],
  ['net', '本机脊髓', '核对机体'],
  ['chip', '器官', '回读状态']
]" />

::: details 展开桌面调用路径

| 能力 | 代码位置 | 验证要点 |
| --- | --- | --- |
| 内置脊髓 | `desktop/embedded_service.dart`、`spinal-cord/runtime/desktop_service.py` | 仅监听本机，按登记复用端口。子进程随 App 退出。独立探针覆盖空机体与冲突。 |
| 器官控制 | `desktop/controls.dart`、`desktop/local_spinal.dart` | 复用 `brain/brain_mcp.dart`。派发前重新检查身份、路由、能力。 |
| 应用部署 | `desktop/deployment_protocol.dart`、`desktop/deployment.dart` | 从签名库选包，预检、确认、安装后回读。不自动重放丢失回执的写入。 |
| Pi 大脑 | `desktop/pi_panel.dart`、`macos/Runner/PiModel.swift` | 复用移动端 Pi 内核和两种画稿编译器。模型只提供建议，匿名标识在本机解析，钥匙串保存凭据。 |

:::

::: details 安卓模块与职责

下面的模块都在 `clients/mobile/lib/`。例如 Pi 要打开月历，`brain/pi_brain.dart` 先读取设备槽位，用户确认后再核对启动标识和槽位。通过 `BrainDevice` 执行启停，通过 `BrainSignals` 通知地图。手机收到肯定回执后才绘制返回信号。远端调用经 `brain/brain_mcp.dart` 再次检查可用能力。

| 模块 | 修改入口 |
| --- | --- |
| `shell/` | `usb_diagnostics.dart` 持有 USB 状态并实现设备接口，`orbit.dart` 组装节点、路由和动作。两者仍共享状态 |
| `brain/` | Pi 任务、MCP、调用轨迹与额度。只有这里决定何时提交任务，绘制层不发指令 |
| `map/` | 共用镜头、节点、链路与往返信号，按屏幕布局组织卫星 |
| `models/` | 模型选择、Pi 桥接、Codex 授权。Android 侧见 `InkModel.kt` 与 `PiCli.kt` |
| `workshop/`、`compiler/` | 墨水工坊负责编辑、预览、安装。编译器只处理输入与产物，当前支持 EE05 Ink |
| `devices/` | USB 通道定义、诊断绘制、EE05 配网。板型说明与会话见 `OrganDescriptor.kt`、`BodyOrganSession.kt` |
| `phone/`、`preview/` | 手机自身作为器官时的媒体与画布、屏幕预览 |
| `shared/` | 通用 UI 与手机 App 自身更新 |

新增模块时检查 `clients/mobile/test/module_boundaries_test.dart` 中的依赖方向。共用绘制、编译和平台模块不能反向导入地图页面。新增器官能力时优先扩展设备描述与会话，避免每种硬件各写一套入口。

:::

## 按改动更新文档

::: details 文档维护对照表

| 本次变更 | 同步位置 |
| --- | --- |
| 新板型或新接口 | [接入硬件](./hardware)、[器官清单](../guide/organs)、板型协议 |
| 新应用或兼容范围 | [应用清单](../apps/)、[宿主应用](./host-app)或[板载 ELF](./elf) |
| 新交互 | [手机指南](../guide/mobile)写现在能做的事，试点版本和实测结果记在[交付清单](../reference/delivery-plan#current) |
| 下一阶段方向 | [路线图](../reference/roadmap)保留目标和缺口，版本边界见[兼容性](../reference/compatibility) |

在 `clients/mobile/` 运行 `flutter analyze` 和 `flutter test`。在 `docs/` 运行 `npm run build`。通过离线测试后，涉及硬件的改动仍需记录真实设备、版本、操作与结果。

:::

## 仓库分工与验收

| 改什么 | 实现位置 | 怎么验 |
| --- | --- | --- |
| 第一个虚拟器官和应用 | `templates/organ`、`templates/app`、`examples/first_signal.py` | [运行示例](./first-signal) |
| 脊髓 | `spinal-cord/runtime/mcp_bus.py` 负责装配，历史、工作流、应用库分别在 `mcp_history.py`、`mcp_workflow.py`、`mcp_library.py` | `make test-runtime` |
| 私有身份与部署 | `user_profile.py`、`hippocampus.py` | 新建空白用户目录，检查身份独立、重复初始化不变 |
| 神经节 | `ganglions/lan` 供有线和双网卡主机共用，`ganglions/cloud` 负责公网服务 | `make test-extensions` |
| 固件 | `organs/boards.json` 列出板型，`port/esp32` 放共享实现，`port/<板型>` 放板级代码 | 运行 `python3 tools/board_matrix.py`，按输出选择 IDF 并编译 |
| 客户端 | `clients/mobile` 使用同一份 `spinal-cord/runtime/nerve_canvas.html` | 生成地图资源，运行 Flutter 测试和调试构建 |
| 应用 | `apps/` 按应用组织，宿主、工作流与板载代码可以属于同一应用 | [应用矩阵](../apps/) |

在 Python 3.12 虚拟环境安装 `pip install -e '.[service,mcp,provision]'`，运行 `make verify` 检查模拟器、接口、扩展和 Git 暂存快照。手机、文档、固件分别构建。

通用检查没有用户数据可比对。发布者还要在自己环境运行 `python3 spinal-cord/check_deployment_privacy.py "$SPINAL_PROFILE_DIR/hippocampus"`，环境变量指向已初始化的私有目录。检查范围为当前索引生成的源码树，不覆盖旧提交。
