# XIAO ESP32S3 Sense 相机

[本板线协议与能力映射](PROTOCOL.md)

OV3660 相机通过 USB 输出 JPEG。网关消费 `FRAME <len>\n` 后的指定字节数，并验证完整 JPEG。

| 事实 | 值 | 备注 |
|---|---|---|
| 相机 | **OV3660**(3MP,PID 0x3660,UXGA 1600×1200 实拍成功) | SCCB SDA=40 SCL=39;XCLK=10 @20MHz;VSYNC=38 HREF=47 PCLK=13;D0..D7=15,17,18,16,14,12,11,48;PWDN/RESET 未接线 |
| PSRAM | 八线 @80M,8MB(R8) | fb_count=2 全走 PSRAM;UXGA JPEG q12 单帧 ~300KB |
| flash | **8MB**(gd 芯片) | ⚠️ 标准版 XIAO ESP32S3 = 8MB;xiao147(S3 Plus)才是 16MB。固件容量错配 = app 阶段 spi_flash probe fail → assert → 死循环(11-19 血泪,见下) |
| 串口 | USB-Serial-JTAG | 打开即复位是 USB 特性;dtr/rts=False 先设后 open;bootloader 日志带 \r\n |
| 控制台行尾 | `CONFIG_NEWLIB_STDOUT_LINE_ENDING_LF=y`(已设) | 默认 CRLF 会把二进制帧流的 0x0A 全部注入 0x0D → JPEG 结构性报废。标记仍按 `\r?\n` 兼容解析 |
| 官方文档 | [Seeed wiki: XIAO ESP32S3](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/) | 相机引脚表在 Sense camera usage 页 |


## 构建与更新

日常更新使用 [统一升级 Skill](../../skills/body-firmware-upgrade/SKILL.md)。用户说「升级工位相机」，工具按设备身份和实测分区匹配镜像，新版本返回可解码的 JPEG 后才转正。

首次部署由设备管理员验证 8 MB Flash、实机分区、当前启动槽及 Bootloader 的回滚能力。旧工程已有 `sdkconfig` 时，构建前核对 `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y`。备份后将带公钥的固件写到非运行槽。旧 Bootloader 的迁移只在首次部署执行。 [统一流程与真机验收](../esp32/README.md)

## 独立 ELF 应用

相机和 LCD147 共用 [ESP32 签名安装槽](../esp32/components/body_elf_slot/)。相机固件拥有采集驱动和帧缓冲，在每帧采集后调用已激活的应用。此应用只在其回调期间借用 JPEG；板端固件继续处理 USB 和 OTA。重启后回到默认 USB 采集，可重新激活已安装 ELF。

相机应用 ID 为 16，发布序号单调递增。初次需要构建并部署带装载器的固件，构建时通过 `-DBODY_OTA_PUBLIC_KEY_FILE=/path/to/public.der` 注入与应用签名匹配的 P-256 公钥。之后用 [相机 ELF 工具](../../apps/camera-preview/sender/install.py)通过当前 USB 连接安装与切换。发布 ELF 在启用取景 Wi-Fi 时发送 QVGA JPEG；Wi-Fi 未配置时每两帧放行一帧 USB JPEG，用于验证装载、调用和退出。取景链路见 [XIAO Cam 取景器](../../apps/camera-preview/README.md)。

```sh
idf.py -C apps/camera-preview/sender -B build/xiao-cam-preview elf
python3 apps/camera-preview/sender/install.py "$CAMERA_PORT" install \
  --elf build/xiao-cam-preview/xiao_cam_preview.app.elf --key "$SIGNING_KEY" --release 1
python3 apps/camera-preview/sender/install.py "$CAMERA_PORT" activate
python3 apps/camera-preview/sender/install.py "$CAMERA_PORT" release
```

### 标准能力验收

0.3.0 补齐带启动标识和代次的 App 生命周期、发布者授权与本机 USB 管理。新版镜像已编译，升级后按以下顺序验收。

1. 通过已验证的签名 A/B OTA 更新；以新 JPEG 和固件版本回执确认试启动。
2. 通过 MCP 读取两个槽的清单，验证旧代次被拒绝。安装、启动、切到另一个槽并停止，确认 USB 新帧可继续读取。
3. 用设备所有者签名授权测试来源，安装签名 ELF 后撤销，确认旧安装失效且设备恢复默认取图。

这些步骤需要实际器官和对应连线。USB 和 Wi-Fi 的画面表现分别验收。

### 云端 OTA

有公网出口的相机 Wi-Fi 构建可启用 `CONFIG_BODY_CAM_CLOUD_OTA`，并将 `BODY_CAM_CLOUD_OTA_CONFIG_DIR` 指向包含 `cam_ota_deployment.h` 的私有目录。头文件提供 `CAM_OTA_BASE`、`CAM_OTA_CERTIFICATE` 和 `CAM_OTA_TOKEN`。相机成功取得 JPEG 且已连接基础设施 Wi-Fi 后，才接受签名云更新及确认试启动。取景器点对点配对模式仍可通过 USB 维护。

发布使用 `port/esp32/publish_cloud_ota.py --board xiao-cam`，清单绑定实物 MAC 和当前构建。部署端保持设备密钥、Wi-Fi 凭据和签名私钥在仓库之外。首装前检查 8 MB 分区和旧槽的回滚能力。验收记录签名升级、新 JPEG、下载中断保留旧槽，以及健康检查失败后的自动回滚。

#### 0.3.0 USB 真机记录（2026-12-03）

| 验收项 | 结果 |
|---|---|
| 签名 A/B OTA | 从 0.2.0 的槽 `0x10` 切到 0.3.0 的槽 `0x11`。首次确认回执丢失，重查确认候选构建仍在运行且 `pending=false` |
| 扫描与取图 | 拓扑通过 USB 接线主机的网关获得本次板端 ACK，报告固件 0.3.0、设备协议 1.0.0。经脊髓调用取得新 1600×1200 JPEG |
| ELF 生命周期 | 两槽清单完整；旧代次请求被拒绝；在图传、省流之间往返切换，再停止回到默认采集 |
| 发布者授权及撤销 | 错误签名被拒绝。用临时第三方公钥完成授权、签名安装和启动，撤销后 App 停止且旧安装无法启动。重新安装原发布来源签名的省流 ELF，保留两个槽并验证新 JPEG |
