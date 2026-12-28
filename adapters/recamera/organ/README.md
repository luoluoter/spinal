# reCamera 器官服务

面向 SG2002 reCamera OS。服务部署在相机本机，调用环回地址的原厂预览 WebSocket。原厂 ISP、传感器、推理模型和 Node-RED 流程继续由 reCamera OS 管理。该包为 Linux riscv64，reCamera Pro 使用不同芯片，需要单独构建和验收。

## 构建和部署

用 `CGO_ENABLED=0 GOOS=linux GOARCH=riscv64 go build -trimpath -o recamera-organ .` 构建。把 `config.example.json` 复制为 `config.json`，设置持久的硬件 ID、随机令牌与 TLS 证书。证书的 SAN 包含脊髓会访问的 LAN 和 USB 地址，两条链路使用同一个设备身份。证书私钥和配置仅保存在该设备上。

把程序、`av_worker.py`、脚本、配置、证书和私钥放入设备侧临时目录，以 root 运行 `sh install.sh`。声光操作复用板端 Python 3、ALSA 与白灯 sysfs。启动脚本落在 `/etc/init.d/S92spinal-organ`，程序落在 `/userdata/spinal-organ`。安装器需要可写分区，遇到同名旧安装会退出。停止和回退先执行 `/etc/init.d/S92spinal-organ stop`，再备份并移出对应文件。

## 接口

| 接口 | 证明什么 |
| --- | --- |
| `GET /v1/probe?challenge=<32 个小写十六进制字符>` | 服务活着，返回挑战回执、硬件 ID、系统启动 ID 和版本 |
| `GET /health` | 当前能从本机预览取到 JPEG |
| `GET /snapshot` | 获取一张 JPEG |
| `GET /inference` | 获取当前板载推理结果 |
| `GET /v1/describe`、`POST /v1/invoke` | 脊髓能力协议 `vision.observe@1`，同一帧的图像与推理结果 |

声光能力通过同一个 MCP `invoke_capability` 入口调用。

| 能力 | 操作 |
| --- | --- |
| `light.set@1` | 用 `enabled` 开关白灯并回读亮度 |
| `audio.play@1` | 播放 16 kHz 单声道 PCM16 WAV，可按需同步闪灯 |
| `audio.record@1` | 录音 250～6000 ms，返回 WAV |

每项接口都使用 HTTPS 和 Bearer 令牌。扫描两条路径时应分别核对回显挑战与同一个硬件 ID。板端服务的 ACK 与拍照、推理可用性分开检查。首次接入依次验证两条链路取图、断开 LAN 后 USB 取图、相机重启后身份一致，以及杀掉器官进程后的自恢复。

[原厂 reCamera OS](https://github.com/Seeed-Studio/reCamera-OS)


登记板端 HTTPS 地址时，在 adapter-sources.json 对应项填写 device_hardware_id，值与设备配置中的 HardwareID 一致。脊髓在 HTTPS 能力声明明确回报 device-local 且硬件 ID 匹配后显示「寄生适配」标记。经网关转发时填写 relay_host，按实际连接填写 transport_medium。
