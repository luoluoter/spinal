# ESP32 设备升级

已加入支持的设备，用户可以对加载 [升级 Skill](../../skills/body-firmware-upgrade/SKILL.md) 的 Agent 说「升级这台设备」。Agent 检查设备是否在线，并从本机发布目录选匹配包。第一次部署由管理员准备，之后用户只选设备。

```mermaid
flowchart LR
    H["用户或 AI harness"] --> U["统一升级入口"]
    U --> R["匹配已登记身份、板型和实测分区"]
    R --> T["Body 设备会话"]
    T --> O["公共 ESP32 OTA 组件"]
    O --> B["板级启动与健康检查"]
```

## 部署端配置

默认读取当前海马体的 `firmware.json`。首次启动默认机体时可迁入旧版固件目录配置，独立机体使用自己的来源。管理员通过已有的板级 USB 流程引入带公钥的固件并核对 Bootloader 的回滚支持，同时在机体所属主机部署目录和签名权限。只登记能在维护窗口直达且可独占的设备连接。

```json
{
  "devices": {
    "工位屏": {
      "board": "lcd147",
      "hardware_id": "<不带冒号的 12 位设备 MAC>",
      "target": "<设备地址:7788 或维护串口>",
      "signing_key": "<部署方私钥的本机路径>"
    }
  },
  "releases": [
    {
      "board": "lcd147",
      "version": "<发布版本>",
      "layout": [3145728, 3276800, 6422528, 3276800],
      "image": "<对应发布镜像的本机路径>",
      "sha256": "<镜像的 SHA-256>"
    }
  ]
}
```

`layout` 是设备报告的 OTA 0 起址、OTA 0 容量、OTA 1 起址、OTA 1 容量，十进制表示。每种布局只发布一个当前版本。发布目录与签名私钥应由部署方管理。USB、网络地址、镜像选择、启动槽与版本指纹由工具处理。

LCD147、XIAO Cam 和 SenseCAP Watcher 已接入公共 OTA 组件。LCD147 保留 Body 帧并以 IMU 验收，XIAO Cam 保留 USB JPEG 流并以新 JPEG 解码验收，Watcher 保留 Body 帧并以画布回执验收。EE05 待接入刷新验收。首次 USB 引入及已被应用独占的设备连接仍需要单独协调。运行中的触屏会话不会被升级工具强行抢占。

### XIAO Cam 验收

更新配置中板型使用 `xiao-cam`，维护连接使用设备所属主机可见的 USB 串口。8 MB 板的 OTA 槽布局是 `[1703936, 2883584, 4587520, 2883584]`。验收按以下顺序：从现有脊髓取基线 JPEG → 首次引入公共 OTA 固件 → 上传中断保留构建 → 试启动超时回滚 → 一键升级并以新 JPEG 确认 → 重启后通过原脊髓取新图。

公共 OTA 组件只接收命令字节并调用回复函数，不引用板驱动、USB/JPEG 格式或通用 `core` 会话类型。板级适配负责承载。LCD147 保留通用帧，XIAO Cam 在现有长度前缀 JPEG 流旁保留独立控制行。

首次引入时应检查板上实际 Bootloader。若候选构建启动后 OTA 元数据仍为 `NEW`，说明这块板还没有进入可回滚的试运行流程。通过 USB 备份当前 Bootloader 和两个应用槽后，按板型引入启用 rollback 的 Bootloader；保留分区表、factory 和 NVS。后续日常 OTA 依旧只写应用槽。

### XIAO Cam 验收判据

| 场景 | 判据 |
|---|---|
| 升级前取图 | 原脊髓入口返回可解码的 1600×1200 JPEG |
| 断传 | 写入首块后主动断开，重新连接仍报告原运行构建 |
| 不确认 | 候选镜像在另一槽进入试运行，等待后重新连接识别到原构建 |
| 正常升级 | 界面按登记名称选择发布包，候选槽返回一张新 JPEG 并完整解码，才签名确认 |
| 幂等 | 同一个升级入口再次检查时报告已是发布版本 |
| 兼容性 | 原脊髓取图入口继续使用相同 JPEG 协议，LCD147 构建与宿主协议测试继续通过 |

若候选启动后状态一直停在 `NEW`，先核对 Bootloader 的回滚支持。未观察到可回滚的试运行状态时，不应判定回滚通过。验收时保持 USB 会话，等待试运行超时后再次查询构建，并用原入口取新图。

### SenseCAP Watcher 验收

更新配置中板型使用 `sensecap-watcher`，标准 Body A/B 布局的槽布局是 `[131072, 4194304, 4325376, 4194304]`。首次有线写入要一次写齐带回滚的 bootloader、A/B 分区表和注入两把公钥的固件，之后才能 OTA；word-card 布局没有第二个应用槽，不能 OTA。

试启动的健康判据是画布回执：候选构建启动后，工具往圆屏不显示的左上角推一块 8 × 8 画面并等 `CANVAS_RET`；板端同样只有成功上屏过才接受签名确认。验收顺序：查询状态 → 上传中断保留原构建 → 不确认回滚 → 正常升级。以上**尚未在真机执行**。

Watcher 的滚轮事件与 OTA 回执同为上行 EVENT `0x30`，工具按长度区分：回执只有 3、7 或 92 字节，滚轮事件固定 5 字节。

## 启动维护命令

以下用于实现该维护窗口的板型，支持的模式见板型协议。

固件从 NVS 的 `body/active_nerve` 读取当前通道，默认使用串口。在会话起始的文本窗口发送以换行结束的 `NERVE:serial`、`NERVE:wifi` 或 `NERVE:ap` 可保存选择并重启。二进制会话开始后，负载按帧解析。Wi-Fi 配置命令为 `SCAN` 和 `WIFI:<ssid>:<pass>`。

支持启动槽文本维护的固件接受文本命令 `SLOT:<分区标签>\n`。固件找到对应应用分区且设置启动分区成功后重启。构建配置和分区布局分别见各板工程的 sdkconfig.defaults 与 partitions.csv。

## 分发已签名的发布目录

发布者把镜像、清单和签名放在同一发布目录。清单 `catalog.json` 使用以下形状，各发布项沿用前文的板型、分区布局、版本、文件名和摘要：

```text
{"format":"spinal-esp32-release-catalog-v1","releases":[<发布项>]}
```

签名者可先用仓库里的工具核对全部镜像的摘要与分区容量，再签名。检查签名需要从可信渠道取得的发布公钥。

```sh
python3 port/esp32/release_catalog.py catalog.json catalog.sig --sign-with /path/to/publisher-private.pem
python3 port/esp32/release_catalog.py catalog.json catalog.sig --verify-with /path/to/publisher-public.pem
```

在部署方的 `firmware.json` 增加顶层配置：

```json
"release_catalog": {
  "manifest": "download/catalog.json",
  "signature": "download/catalog.sig",
  "public_key": "trust/publisher-public.pem"
}
```

启用后，升级入口先验证发布目录签名，再尝试连接设备。发布公钥由部署方配置，不能使用下载包里自带的公钥建立信任。匹配到板型及实际分区后，再验证选中镜像的摘要、容量和版本。发布目录签名用于验证分发来源，板端 A/B OTA 仍使用已有的设备升级授权和健康检查。老部署可继续使用本机内嵌的 `releases` 配置。

### 从 HTTPS 发布源获取

在 `release_catalog` 配置中加入 `"base_url": "https://firmware.example.com/spinal/"`，把 `manifest` 和 `signature` 改为发布目录下的文件名，例如 `catalog.json` 和 `catalog.sig`。可信发布公钥仍用本机路径。源地址使用有效的 HTTPS 证书，文件需在该地址直接可取。

工具先读取清单和签名，验签并核对实物后只获取匹配镜像。下载量按清单、签名和设备非活动槽的大小限制。下载失败、重定向或摘要不符会结束本次升级，板端不会收到镜像写入请求。原有本地目录配置不需要修改。

## XIAO ESP32-S3 空白板安装包

维护者从对应板型的 ESP-IDF 构建目录打包。支持 `cam`、`lcd147`、`ee05` 和 `hand`。以相机为例：

```sh
python3 port/esp32/bootstrap.py publish cam port/xiao_s3_cam/build/flasher_args.json ./cam-first-install --sign-with ./release-private.pem
python3 port/esp32/bootstrap.py plan cam ./cam-first-install --verify-with ./trusted-release-public.pem
```

发布时使用发布私钥。核验时使用从可信渠道单独取得的发布公钥。计划以 JSON 返回，包含各段镜像及其地址、大小和摘要。命令全程离线处理文件；数字签名绑定发布者声明的板型，实际接入的硬件型号仍需确认。已在使用的板卡按前文走 OTA 或独立迁移流程。

MCP 可以通过 `check_first_install` 核验本地安装包。管理员将可信公钥放在服务设置目录的 `first-install/release-public.pem`，将各安装包放在 `first-install/<板型>/`，例如 `first-install/ee05/manifest.json`。运行时发布归档若要提供这个检查，应同时包含 `port/esp32/bootstrap.py` 和 `port/esp32/release_catalog.py`。

从 HTTPS 发布目录暂存时，在已安装脊髓 Python SDK 的环境中执行：

```sh
python3 port/esp32/bootstrap.py stage ee05 ./first-install/ee05 --verify-with ./first-install/release-public.pem --from-https https://releases.example.org/spinal/ee05/
```

目标的父目录须已存在。每次暂存写入一个新目录。可信公钥由管理员从独立渠道配置。

如需让 Agent 下载，管理员可在同一个设置目录下的 `first-install/sources.json` 写入板型到 HTTPS 发布目录的映射，例如 `{"ee05":"https://releases.example.org/spinal/ee05/"}`。Agent 调用 `stage_first_install` 时只传板型。已有包会重新核验，替换版本由管理员维护。

维护者可以在独占目标串口、让空白板进入 Bootloader 后，用安装了 esptool 5.6 的 Python 环境执行：

```sh
python3 port/esp32/bootstrap.py flash-blank ee05 ./first-install/ee05 --verify-with ./first-install/release-public.pem --port /dev/ttyACM0
```

确认提示出现时，先查看实物标识，再输入板型。该入口要求完整读取全片且每个字节均为擦除状态。写入后会校验四段镜像。操作完成后手动复位并运行器官扫描，分别确认首次启动和设备登记。若写入中断导致板上已有数据，需走对应板型的维护恢复流程。

本机网页也提供空白板写入。维护者在脊髓的 Python 环境安装项目的 `provision` 额外依赖后重启服务，在「神经链路 → 设备接入 → 准备空白板」选择实物型号并准备安装包。让板进入下载模式，按页面显示的 USB 端口核对并确认写入。写后手动复位，等待自动发现。

查询签名固件发布目录可用 `upgrade.py --list-releases`，或通过 MCP 调用 `list_board_firmware_releases`。返回板型、版本和 OTA 分区布局。查询只读取和核验目录，不读取镜像、不连接设备。准备实际升级仍须使用设备身份和分区布局检查。
