# 手机器官、USB 会话与固件维护

[返回手机工程](../README.md) · [当前操作指南](../../../docs/guide/mobile.md)

命令默认从 `clients/mobile/` 执行。

Flutter 使用从脊髓打包的神经地图。浏览器预览使用演示数据，USB 和蓝牙功能需要在手机上验证。

在本目录执行：

```sh
python3 tool/bundle_canvas.py
flutter pub get
flutter run -d chrome
```

连接 Android 或 iOS 设备后，可用 `flutter run -d <device-id>` 运行原生 WebView 版本。修改脊髓 Canvas 后，重新执行打包命令。

Web 预览使用本地演示数据。Android 和 iOS App 在器官模式且处于前台时提供手机器官的健康接口，端口为 17889，器官 ID 在安装内持久保存。Android 已用于局域网联调。

在脊髓用 `register_organ` 登记一次，`kind` 填 `mobile`，`organ_id` 用手机详情显示的 ID，`endpoint` 填手机局域网 IPv4 地址加 `:17889`。脊髓会核对返回的 ID 与协议版本，并在画布上显示在线状态。手机换 IP 时更新同一条登记。

Android 器官模式提供截屏（Body App 窗口）、拍照、录音和扬声器自测。脊髓登记手机后，用 `list_capabilities` 查找 `screen.capture@1`、`camera.capture@1`、`audio.record@1` 和 `audio.play@1`，用 `invoke_capability` 调用。远程请求在手机前台逐次确认。录音输入为 `duration_ms`，支持 250–5000 毫秒；播放输入为 `wav_base64`，支持 5 秒以内的 PCM WAV。

器官模式的神经链路显示已连接脊髓提供的真实拓扑。脊髓核验手机身份后，沿用局域网连接同步只读拓扑；同步中断时标出上次快照。

在 Android 的「设置 → USB 维护」中打开 Type-C 器官诊断。手机通过 USB Host 枚举已连接设备，显示 VID/PID。接入 ESP32-S3 原生 USB Serial/JTAG 后，可授权 App 发送一次 Body PROBE，验证本次随机挑战回执，并显示设备回报的板型、运行固件和协议版本。USB 已枚举但没有有效回执时，页面分别报告两层状态。诊断不写 Flash、切换启动模式或安装固件；其他 USB 转串口芯片目前只显示枚举结果。

安卓手机用数据线直连 EE05 后，在「我是脊髓 → Type‑C 器官诊断 → 工作模式 · ELF」查看板载应用。固件 0.5.10 起，选中未运行的应用可点「卸载」并确认。手机收到板端回执后会重读清单。正在运行的应用先停止。卸载电子书 ELF 保留已导入的书页，Mac 阅读器仍可向 EE05 下发页面。

## 手机直连升级 EE05

Body 0.2.4 与 EE05 0.5.26 起，EE05 保持 Wi‑Fi 模式即可在「工作模式 · ELF → 更新 EE05 固件」由手机检查和确认官方更新。固件由 EE05 通过已配置的 HTTPS 渠道下载，设备验签、写入备用槽并试启动。手机显示进度，重新连接后以同一硬件 ID 和确认版本为准。「从文件刷录固件」用于独立 USB 链路下的维护。

在安卓工作模式点「更新 EE05 固件」，选择自己构建或信任来源的 EE05 应用固件 `.bin`。App 校验文件摘要，核对 USB 与 ROM 报告的设备标识，并读取板上的实际分区表和已确认的启动槽。只烧备用应用槽，核对写入摘要后交给原固件切槽，保留旧槽和启动记录备份。新固件须持续通过 USB 握手。升级期间保持手机和板连接。

2026-12-07 用安卓直连 EE05，从 0.5.9 升到 0.5.10，再从手机卸载电子书 ELF。USB 会话重连后，板端清单只剩月历和壁纸。Android 构建需 NDK 和 CMake 3.22.1，构建时按固定提交和摘要获取 [Espressif 烧录库](https://github.com/espressif/esp-serial-flasher)。

连接 LCD147 后，手机持有同一个 Body USB 会话。诊断页持续解析 IMU、电池、声强、触摸和按键的现有事件帧，基于现有 PROBE 保活。切到工作页后，沿用板端 LIST/ACTIVATE/RELEASE；签名 `.spinalapp` 通过 BEGIN/APPEND/COMMIT 安装，签名、序号和童锁由板端裁决。离开页面或断线会释放 USB 接口。按键和触摸受 LCD147 现有路由及正在运行的 App 资源所有权约束。

安卓 0.2.1 起，在 USB 直连器官的「工作模式 · ELF」打开「官方应用」。App 依据已连接的板型、固件和槽位筛选，先验证目录签名和包摘要，安装后再读板端清单。EE05 0.5.23 的目录有月历、壁纸面板和电子书阅读器。更新正在运行的应用前，先点「停止当前 ELF」。

试点中继用 `BODY_BOARD_APP_RELEASE_DIR` 暴露只读路由 `/v1/board-apps/`。LCD147 目录在根路径，EE05 目录在 `ee05/`。各目录只放公开的签名 `index.json` 和对应 `.spinalapp` 文件，沿用[板载应用发布流程](../../../port/ELF-APPS.md#从已配置的-https-发布源取-app)。试点沿用现有中继证书与各板型发布公钥。

「开始触摸与按键测试」经用户确认后用现有 ELF RELEASE 和 CANVAS 指令临时接管 LCD147 画布，显示板端上报的触摸和按键。正常结束时尝试恢复原 ELF，然后关闭 USB 会话以释放画布。IMU 模型按加速度估算俯仰与横滚，动画插值只用于显示。电池仪表使用板端电量，声强条随 RMS 事件变化和衰减。

手机器官还提供 `light.set@1`，输入 `{"enabled": true}` 开灯或 `{"enabled": false}` 关灯。远程操作在手机上逐次确认，开灯 15 秒后自动关闭。iPhone 真机验收需要设备信任与 Xcode 的 iOS 开发签名；模拟器没有物理手电筒。

在 Android 的「我是脊髓 → LCD147 图传发送端」用板端取景器相同的 32 字节口令启动。发送端只绑定手机的 Wi‑Fi IPv4，在 TCP 8091 接受一个取景器，验证口令后连续输出四字节大端长度和 320×240 JPEG。截图按比例放在取景器实际显示的中央 320×172 区域。选择「Body App」时，切到后台或离开页面会停止发送。LCD147 取景器需要装好并配置手机地址，详见 [图传部署](../../../apps/camera-preview/README.md)。

投屏页默认选「USB 直连」，用现有 Body CANVAS 的 RGB565 批帧协议，手机转换画面，LCD147 提交后回执。USB 连接器官，无需同 Wi‑Fi；结束后尝试恢复原 ELF。「Wi‑Fi 取景器」继续用 TCP JPEG，并要求 LCD147 自身选择 Wi‑Fi 通道启动、安装配置了手机地址的取景器 ELF。手机切换发送方式不会修改板端配网或重启。

USB 投屏默认使用「流畅优先」。手机把画面降到 80×43 后再映射到 LCD 的 320×172 像素，并按画面内容选择压缩方式。需要看细节时，可在投屏过程中切换到「清晰优先」。页面显示 LCD147 确认的近期帧率。

开启「LCD147 触摸回控」后，USB 整屏投影支持在 LCD147 上轻点或滑动，松手时发送对应手势。首次使用需到 Android 无障碍设置启用「Body LCD147 触摸回控」。停止投影或拔下 USB 后结束回控。

两条图传链路共用「横放 LCD／竖放 LCD」和「完整显示／铺满裁切」。竖放时将 LCD147 向左转 90°；手机按物理方向旋转并缩放图像，切换随下一帧生效。

选择「整个手机屏幕」时，Android 用系统 MediaProjection 授权建立整屏采集，并通过前台服务维持。Body 留在后台时仍向 LCD147 发帧，可以切换到其他 App。用户可从发送页或系统共享通知停止。当前只传画面，受保护内容由系统屏蔽。

## 通过脊髓 MCP 调试 USB 器官

在安卓上打开「我是器官」，让脊髓登记并验证这台手机。调用 `list_capabilities` 可看到 `usb.debug@1`。用 `invoke_capability` 先传 `{"action":"list"}` 枚举 USB，再传 `action`、枚举得到的 `device_id` 和 `board: "xiao147"`。当前支持 `inspect` 读诊断状态和 ELF 清单，`elf_start` 启动指定 `slot`，以及 `elf_stop` 停止当前 ELF。

每次操作由手机端确认。手机核对 USB 直连板型，执行后释放 USB 会话。若板端拒绝启动，MCP 返回 `board_error`、板端回执和当前运行槽位。

## Watcher USB 固件升级

在 Android 的「Type‑C 器官诊断」连接 Watcher USB 数据口，点「更新 Watcher 固件」。目前支持 Watcher 的 CH342 双 CDC 接口和原厂双 12 MiB 应用分区。需要当前固件已经支持 Body 签名 OTA，例如已安装的独立语音版本。

使用「手动授权升级」时，手机在选择本地固件后，按写入、重启和必要时的试启动确认逐步显示授权码。每次复制授权码给发布者，粘贴返回的签名继续。保持 USB 数据线连接。发布者可用 `tool/sign_watcher_usb.py` 隔离保存私钥，为 `write`、`reboot` 或 `confirm` 分别签名。首次签名须用 `--image` 校验精确的发布镜像。应用核对设备身份、分区、镜像、写入回执、重启后的固件指纹和显示回执。

### 自动签名

Android 在「签名服务设置」里一次性保存 HTTPS 地址与专用访问令牌。之后点一次「升级」，App 从同一服务下载已批准的固件并校验 SHA-256，再自动申请写入、重启及必要的试启动确认签名。签名设置由 Android Keystore 加密；「手动授权升级」仍可选择本地文件并离线使用。

签名端通过 `ganglions/cloud/watcher_signer.py` 提供接口。运营者设置独立的 `WATCHER_SIGNER_TOKEN`（至少 32 个字符），以目标 MAC、批准的镜像和发布私钥启动：

```sh
python3 ganglions/cloud/watcher_signer.py --mac WATCHER_MAC --image APPROVED.bin --key OTA_KEY.pem
```

服务监听本机 `127.0.0.1:9486`，通过 HTTPS 提供 `/v1/watcher/sign` 和 `/v1/watcher/firmware`。可部署 HTTPS 反向代理，或用 `--tls-cert` 和 `--tls-key` 在服务端终止 TLS。App 填完整签名 URL，固件从同一服务获取。服务只为指定 Watcher 和精确批准的镜像发起写入授权，后续授权须持同一会话票据。若写入后签名连接中断，保持已安装固件运行并重启 Watcher，再发起一次新的升级。
