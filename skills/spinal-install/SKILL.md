---
name: spinal-install
description: 为用户当前的 AI harness 安装或升级脊髓 Skill，启动共享后端，从当前 harness 验证 MCP。
---
优先复用当前完整源码目录，解压版无需 Git 或远端。先检查本地改动。缺少源码时才从用户提供的地址克隆到持久目录。如果仓库拒绝访问且本机也无可用 checkout，请用户提供已有访问权限的地址或可信的本地副本。以下路径相对仓库根目录。

### 第一次安装

- 用户只想体验时，直接打开根目录 `START.html`。若要验证完整 MCP 安装链路而不保留服务，运行 `python3 spinal-cord/install.py --check`。它使用临时海马体和空闲回环端口，验证后停止，不扫描硬件，不登记到 Agent。
- 用户要接入设备时，直接使用下面的安装器。它会初始化当前用户的海马体、核对已登记的服务并选择可用端口。未登记时无需先向默认端口查询身份。独立机体先指定仓库外的绝对目录 `SPINAL_PROFILE_DIR`，安装、维护与启动服务时沿用同一路径。
- macOS 或 Linux 使用 Codex 时，在源码根目录运行 `python3 spinal-cord/install.py --codex`。没有系统 Python 时可用 `uv run --no-project --python 3.12 spinal-cord/install.py --codex`。安装器自动选用 uv 或 Python 3.12，在用户目录创建依赖环境，按身份复用或启动本机服务，验证 MCP 并登记到 Codex。缺依赖时由 Agent 准备 uv 或 Python 3.12 和 venv，避免要求用户手工配置。
- 使用其他 Agent 时省略 `--codex`，将安装器输出的实际 MCP 地址登记到该 Agent 的 Streamable HTTP 配置。首次安装时默认端口为 8767，已占用时自动改用空闲端口。已有同名 Codex 配置指向其他地址时保留原配置，为新机体选独立名称。
- 在当前 Agent 中登记 `skills/` 下的相关目录。支持目录链接时链接到原目录，保留源码和运行时路径供升级。Codex 可用 `codex mcp list` 和 `codex mcp get spinal` 核对登记。当前会话还没加载新工具时再请用户重开会话。
- 在实际 Agent 会话中先调用 `hippocampus_status` 核对身份、端口与 MCP 状态，再调用 `list_organs`、`list_capabilities`。用户要扫描时用 `scan_nervous_system`，区分已连接、待接入和已验证。根据本次 `topology.hosts`、`topology.links` 和 `agents` 画图，主机用 `gateway_label`，链路用 `protocol` 和 `state` 标注。设备为空时可调用 `first_signal` 并展示返回的本地预览链接，明确这是虚拟屏。权限不足时说明具体工具与用途，不把安装器回执当作 Agent 会话验收。

### 无硬件体验

在新会话核对机体后可调用 `virtual_scene(scene="note", step=0, lang="zh")`，把返回的本机链接交给用户。可切换至 `agenda`、`pet` 和 `price`，每个场景三步。相机、日程、商品和倾角均为固定示例。浏览器只在用户点朗读且有本地语音时读出字幕。演示工具、画稿格式和接入真机所需能力见[场景库](../../docs/guide/scenes.md)。

### 海马体与换机

Mac 可双击 `spinal-cord/restore.command`，选择自己的加密包并在本机输入口令。恢复完成后 Finder 会选中独立的机体副本，保留恢复路径供核对，切换前先确认目标。

核对机体身份后，用 `hippocampus_overview` 看分类占用、信号留存和本机备份。普通 JSON 用于选择性迁移，不含项目源码和个人笔记。要保留整套个人资料时，指导用户双击 Mac 源码内的 `spinal-cord/backup.command`，或在自己的终端运行 `python3 spinal-cord/runtime/profile_vault.py local`。不要在聊天、MCP 或命令参数中索取口令。让用户把归档另存到可信设备，并在还原前重新校验。恢复只写入不存在的新目录，核对后再登记服务。参考[操作与范围](../../spinal-cord/HIPPOCAMPUS.md)。

### 服务维护

安装器启动当前登录环境中的独立后台服务。电脑重启后可重复执行原命令。需要登录后自动启动时使用安装器首次输出的绝对路径命令，交给当前用户的 LaunchAgent 或 systemd 服务。先核对原服务及身份，在维护窗口切换，避免同一机体重复启动或争用 USB。用实际 MCP 握手复核。

首次建立独立测试机体时可加 `--port 0 --no-device-workers` 选空闲端口并禁用设备扫描。此选项不会更改已启动服务的工作模式。设备写入依赖随新安装提供，旧服务仅在需要首次烧录时按[安装说明](../../spinal-cord/README.md)安排维护。

### macOS 首机验收

- 启动服务前登记 [声音文字理解 Skill](../spinal-speech/SKILL.md)，按其流程判断本机脑区是否适合装载。脊髓可先启动，之后按需启用转写。
- 从当前 harness 查询 `list_organs` 和 `list_capabilities`，确认拓扑包含当前 Mac，核对本机发现的 `mac-camera`、`mac-microphone`、`mac-speaker` 和已装载的声音脑区。媒体权限由实际调用验证，首次发现只报告配置状态。
- 用户要求实测媒体时，按 [器官 Skill](../spinal-organs/SKILL.md) 处理 macOS 权限并核对取样结果。声音脑区用合成样本验收。

### 换电脑时恢复脊髓

用户说「备份我的脊髓」时，优先调用当前机体的 `backup_user_profile`，得到备份 ID、保存位置和内容数量。备份包含器官登记、可迁移 App、流程和待重接拓扑。给用户报告文件位置和未随包保存的内容，避免在对话中输出拓扑配置原文。备份按私有文件管理。旧服务可用 `spinal-cord/organ_backup.py export-profile <settings> <backup>`。

用户说「把我的脊髓迁到这台电脑」时，请用户选好本机上的备份文件。优先用 `import_user_profile` 传所选文件的绝对路径，先预览内容数量并取得备份 ID。已经有新机体的备份 ID 时，可直接用 `restore_user_profile` 预览。用户确认后调用 `restore_user_profile`，传预览返回的 ID 和 `apply: true`，恢复到新的未启用配置。旧运行时可用 `restore-profile <backup> <new-settings> --dry-run` 预检；确认后去掉 `--dry-run`。旧的分项备份继续使用 `restore`、`restore-apps`、`restore-topology`，顺序为器官登记、App 仓、待重接计划。

如有 `topology-reconnect.json`，把其中的远端地址、器官和转发端口当作候选。让用户认出目标主机，通过已有信任的 SSH 用 `add_relay_brain` 重新接入；适配器按 [接入指南](../../spinal-cord/ORGAN-ADAPTERS.md) 在新主机配置相应证书和凭据。旧路径变了就重新探测，保留同一逻辑器官 ID。使用新设置目录和独立端口启动候选 MCP 后，从当前 Agent 验证实际设备调用，再切换日常连接。在用户确认原因前，保留仍在使用的实例供回退。

### 用户想接入一台新设备

用户说「接上刚插的设备」时，先用 `list_usb_setup_candidates` 查看本机发现结果和可接回的设备，几秒后仍没看到设备就请用户核对数据线和供电。旧版没有这个工具，或用户要检查远端设备时，用 `scan_nervous_system` 查看 `setup_candidates`。根据板型和板端应答，告诉用户接下来需要做的一件事。用户也可以在「神经链路 → 设备接入检查」查看本机建议。 如果返回 `usb_serial_conflict`，请用户核对实物，只留下要接入的那一台，然后重新扫描。冲突解除前暂停初始化。 如果返回 `usb_in_use`，说明另一个程序正在使用设备。请用户结束该程序对设备的占用，再重新扫描。

若返回 `usb_identity_unavailable`，说明本机已识别板型，但当前 USB 路径没有稳定设备标识。先核对直连或该板型支持的其他接入方式，单凭端口名无法在拔插后确认同一台设备。

拿到明确设备身份后，按器官 Skill 完成对应板型的接入，并做一次真实的能力调用；已保存器官优先保留原 ID。仅看到 USB 端口、没有应答或协议不匹配时，先定位原因，避免根据端口或超时猜测板型、自动烧录。

用户确认是空白 XIAO 板并提供实物板型后，用 `check_first_install` 查询安装包。有维护者配置的发布源时，可用 `stage_first_install` 下载并核验。失败时根据 `reason` 说明缺的是本地包、发布源、该板型的发布项还是可信公钥，再请维护者补齐对应内容。 安装包通过核验后，查看 `writer_status`，分别处理写入工具缺失、版本不兼容或无法检查端口占用。需写入时按[空白板安装指南](../../port/esp32/README.md#xiao-esp32-s3-空白板安装包)由维护者确认目标串口并操作。板子复位后，用运行时新出现的 USB 端口调用 `check_first_install_boot`。若释放端口时返回了 `usb_identity`，将它作为 `expected_usb_identity` 一起传入。若标识无法核对，先请用户核对实物，再确认新出现的连接是否是本次安装的板子。只有返回该设备的器官 ID 后，才在同一器官上试拍、试显示或测试用户需要的能力。

恢复本机 USB 器官时，可用 `list_organs` 核对旧登记、当前自动发现的器官 ID、板型与 USB 标识。请用户确认实物和两条登记，以及没有流程在用这个临时 ID，然后调用 `restore_usb_binding`，传原 `organ_id`、临时 `discovered_id` 和 `usb_identity`。成功后用原 ID 验证一次实际能力。此入口适用于当前本机单一匹配的已识别设备，远端的设备仍按待重接计划处理。

### 升级前验证候选运行时

维护者可以用 `spinal-cord/runtime/check_upgrade.py --runtime-root <版本目录> --settings <隔离样本的设置文件>` 检查已安装和候选版本，把报告保存为 JSON。候选版本用 `--baseline <已安装版本报告>` 比对工具清单、输入输出 schema、协商版本和登记数量。使用兼容的 Python 运行环境，在隔离配置上验证。检查只启动 MCP 应用，不启动串口、设备轮询、远端中继工作线程，也不替换当前服务。报告变化需要复核后，再安排现用目录的候选切换和真机验收。

明确由试启动器管理的实例，可以在维护窗口以 `spinal-cord/runtime/supervise_upgrade.py` 提供独立的 `--selection`、`--settings`、`--port`、当前和候选 checkout 及各自的 Python。演练时指定 `--no-device-workers`。选择文件仅在候选 MCP 启动检查通过后更新。候选启动失败会尝试在同端口启动旧版。保持已有服务运行时，应使用不同端口与隔离设置目录。此检查不能替代在实际设备上的回归。

已由监督器启动并通过 MCP 检查的运行时若异常退出，存在上一版本时优先回退。没有上一版本时，监督器在同端口重启当前版本一次。监督器本身仍需由主机的服务管理器启动。

从正式发布源升级运行时时，先从独立渠道核对可信发布公钥。用 `spinal-cord/runtime/runtime_release.py stage <明确版本> <新的候选目录> --verify-with <可信公钥> --from-https <发布源目录>` 暂存签名候选包。可用 `--from-directory` 验证已下载的包。准备候选 Python 环境后，依次走兼容性预检、备份和候选试启动。暂存动作不切换运行中服务。

已有独立启动器实例时，可用同一启动器的 `--release-source`、`--release-version`、`--release-public-key` 和 `--stage-root` 从发布源取包并试启动。用 `--release-expected-sha256` 传更新检查返回的 `candidate_sha256`，锁定用户已确认的候选。保留旧版本和可用的 Python 环境。用隔离配置演练通过后，真实切换前备份用户数据，并核对原有设备及 App 的实际功能。

试切前确认当前运行实例已退出、原设置确实位于专用配置目录。启动器默认在旁边创建私有副本供候选使用，也可用 `--trial-profile <新目录>` 指定位置。旧版回退时从原目录启动。试运行产生的副本留给用户检查，含凭据的副本只在本机私有保存。主机外的持久状态或设备写入另行验收。

### 换电脑后接回设备

新机体启动后，先调用 `list_profile_reconnect` 和 `list_usb_setup_candidates`。优先用接回清单里的 `label`（设备用途或神经节名称）告诉用户哪些可以现在接回，哪些还缺连接信息。没有标签时，用设备类型和用户能认出的实物特征。示例：「我找到你原来的货架电脑和一台 USB 相机。确认这台相机就是原来的货架相机，并一起接回吗？」

- 对应关系明确的设备放在同一次确认里。只看到 USB 端口、发现多台同型设备、或原来的连接位置有变时，只问区分这些设备所需的信息。需要凭据的设备可以留待稍后，先接回已确认的设备。 清单里的 `saved_ganglion_id` 是备份中的接线位置提示。可以据此把同一台电脑上的设备一起说明，接回后仍逐台验证。
- 经确认后，已有连接位置的神经节用 `reconnect_ganglion` 验证并登记。用户确认了新位置时，才传新地址或 SSH 目标。 对已配置可信网关、且用户同时确认的 EE05 和 XIAO 相机，可一次调用 `reconnect_device_gateways`，只传这批确认后的器官 ID，再逐项回报结果。通过 USB 找到的旧器官按前文用 `restore_usb_binding` 保留原 ID。
- 接回后按用户需要逐台试一次能力，再刷新清单。已配置网关的 EE05 可用 `ee05_status` 并传 `via_gateway=true`，让接回清单采用板卡的在线回执。若换机后刚在本机服务目录配置了原 EE05 网关，用户确认后调用 `reconnect_display_gateway` 即可核对板端状态并接回原器官。用同样方式配置好原 XIAO 相机的可信 HTTPS 网关后，可以用 `reconnect_camera_gateway`。Agent 会先核对原网关并读一张新图，再接回原器官。将神经节可达和下游设备在线分别说明。例如「货架电脑已连上，货架相机能拍照，价签网关还需要授权」。部分设备失败时，保留已接回的设备，仅处理剩余项。

发布运行时先用 `spinal-cord/runtime/runtime_release.py review-commit <提交>` 查看实际归档文件和提交摘要。检查清单中文件的内容，尤其是文档和示例里的标识与地址。确认后用 `package-commit <版本> <已审查的提交摘要> <发布目录> --sign-with <发布私钥>`，再暂存并试启动。打包只读取提交中的框架文件。

若本机扫描器占用的是用户已核对、尚未识别的空白板端口，可调用 `pause_usb_for_first_install`，传本轮发现清单的 `port`（设备路径）和 `setup_id`。如果提示 USB 连接已变化，先重新扫描并请用户确认实物。等返回 `scanner_released` 后交给维护者的写入入口。成功或取消后调用 `resume_usb_after_first_install`，复位后查询新出现的运行端口。这个交接只释放本实例扫描器持有的连接，维护者仍应确认串口没有被其他进程占用。

用户只问「有更新吗」时，可调用 `check_runtime_update`。部署者在设置目录提供 `runtime-update-source.json`（仅含 `base_url`）和 `runtime-release-public.pem`。它只读并验签清单，报告现用版本和候选。未通过签名暂存安装的 checkout 可能显示当前版本未知。发现新版后仍按用户请求走备份、候选预检、试启动与回退。

用户明确要求准备已查到的候选时，可调用 `stage_runtime_update`，传 `candidate_version` 和 `candidate_sha256` 对应的 `version`、`expected_sha256`。下载成功返回独立候选目录。用兼容性预检和试启动器验收，不要把「已暂存」当成「已更新」。

暂存候选后，经用户同意可调用 `preflight_runtime_update`，传同一版本与摘要。预检在临时的机体副本上读取新旧 MCP，报告工具或登记差异，并核对同机升级中需要保留的本机 App。现用实例不会因预检而切换。若候选需要不同的 Python 依赖，请用维护工具为它准备独立环境后再验证。

新主机上已由管理员配置云端器官的同一逻辑 ID 和凭据时，用户确认后可调用 `reconnect_cloud_organ`。成功只表示服务声明已核验，再按用户请求测试具体能力。若返回 `saved_endpoint_requires_confirmation`，先请用户确认新的服务地址，再传 `confirm_changed_endpoint: true`。若已有不同连接，先复核配置与当前使用情况。 若工具或接回清单提示 `authorization_required`，告诉用户需要重新授权云端服务。凭据更新并经用户确认后再接回，试一次实际能力。
