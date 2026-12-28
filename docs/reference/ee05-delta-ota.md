# EE05 固件差分 OTA 技术实现

EE05 0.5.29 起支持签名差分 OTA。用户从设备「固件更新」或 Body App 设备详情的「固件更新」检查并确认。手机显示状态，EE05 通过现有 Wi‑Fi 下载。0.5.28 需先全量更新到 0.5.29。

<PathSketch :steps="[
  ['wave', '差分下载', '失败转全量'],
  ['lock', '校验镜像', '写入备用槽'],
  ['chip', '试启动', '回报版本']
]" />

## 实测收益与选型

用试点实际发布的 0.5.27 和 0.5.28 应用镜像在主机生成补丁并还原。两种方式还原出的镜像与正式 0.5.28 镜像逐字节一致。

<div class="byteplot">
  完整镜像 <b>1,262,096 B</b>
  <div><i style="width:100%"></i></div>
  detools · 采用 <b>53,755 B</b>
  <div><i style="width:4.26%"></i></div>
  BSDIFF4 · 对照 <b>29,635 B</b>
  <div><i style="width:2.35%"></i></div>
</div>

同一版固件，detools 少下载 **95.7%**，BSDIFF4 少 **97.7%**。这是主机实验，实际节省量随版本变化。

::: details 编码参数、另外三次测量和 SDK 来源

同一 detools 配置还核对了前三次正式发布。0.5.24 → 0.5.25 为 34,311 B、0.5.25 → 0.5.26 为 49,270 B、0.5.26 → 0.5.27 为 19,815 B，三次还原结果的 SHA‑256 均与对应正式镜像一致。

首版采用 ESP-IDF 5.5.3、Espressif `esp_delta_ota` 1.1.4 和 detools 0.53.1。53,755 B 属于 0.5.27 → 0.5.28 的主机结果，设备端耗时和峰值内存仍待采样。Android 自身更新的 `BDP1` 使用另一套编解码，固件和 App 共用分发思路，各自保留制品格式。 [ESP Delta OTA 组件](https://components.espressif.com/components/espressif/esp_delta_ota) · [流式解码接口](https://github.com/espressif/idf-extra-components/blob/master/esp_delta_ota/include/esp_delta_ota.h)

:::

## 发布和设备边界

::: details 查看构建与传输边界

<ol class="doc-flow" aria-label="EE05 差分固件 OTA 的实现流程">
  <li><strong>离线发布</strong><span>以已发布的基线和目标镜像生成补丁，还原核对后签名</span></li>
  <li><strong>HTTPS 静态分发</strong><span>按当前构建提供全量清单，以及可选的签名差分描述和补丁</span></li>
  <li><strong>EE05 合成</strong><span>读取当前槽的基线，流式写备用槽并验证完整镜像</span></li>
  <li><strong>设备确认</strong><span>通过健康检查后确认新版，失败恢复旧版，手机和设备菜单读同一状态</span></li>
</ol>

| 组件 | 复用与新增改动 |
| --- | --- |
| 发布工具 | 保留 `port/esp32/publish_cloud_ota.py` 的板型检查、镜像校验和 WOT2 签名。在同一发布流程增加可选基线、detools 生成、主机等值还原检查和差分描述签名。 |
| 静态中继 | 沿用 `ganglions/cloud/watcher_signer.py` 的设备鉴权、构建键选择和按摘要取镜像。增加同一设备目录下的差分描述和按补丁摘要取文件的只读路由。对象先上传，签名清单最后切换。 |
| 设备 OTA | 在 `body_cloud_ota` 的现有工作线程增加选路和流式合成，复用互斥、启动槽提交和健康检查。首版用编译选项只在 EE05 引入解码组件。 |
| EE05 与安卓 | 设备菜单和安卓 USB 更新命令继续调用同一个检查／安装工作流。App 无需保存设备 OTA 凭据，差分与全量由板端决策。 |

:::

### 签名描述与基线识别

::: details 基线匹配与签名字段

继续以已验签的 **WOT2 全量清单**作为升级授权，保持旧固件兼容。差分是额外传输选项。独立签名描述 `WDP1` 的正文按下表顺序编码，多字节整数用小端序。末尾附 DER ECDSA 签名，签名输入为域字符串 `BODY-FW-DELTA-V1` 的 ASCII 字节紧接正文。板型和设备范围继承被绑定的 WOT2，发布器与设备共享签名夹具。

| 字段 | 验证用途 |
| --- | --- |
| `magic[4]`、`algorithm:u8` | `WDP1`，算法 1 表示首版锁定的 detools sequential、heatshrink 编码。 |
| `full_manifest_sha256[32]` | 对正式 WOT2 的完整文件字节计算 SHA‑256，含其签名。目标版本、构建、完整长度和目标镜像摘要从 WOT2 读取。 |
| `base_build[32]`、`base_size:u32`、`base_sha256[32]` | 构建指纹用于找候选。设备实际读取当前应用分区前 `base_size` 字节核对摘要，用于确认补丁能应用。 |
| `patch_size:u32`、`patch_sha256[32]` | 用于选择静态对象、限制读取长度和校验实际下载内容。 |

差分描述用现有固件发布密钥签名，验证在进入解码器前完成。差分包下载和镜像输出分别计算摘要，两个摘要及声明长度都须一致。URL 从已配置的 HTTPS 源和已签摘要派生，维持现有证书校验。按构建查询使用现有 `X-Body-Firmware-Build`，新路由缺失、返回 404 或协议不兼容时直接按全量走。发布目录同时保留 WOT2 和完整镜像。

:::

## 设备执行顺序

::: details 写入、验签与失败回退

1. 用户确认目标版本后，复核当前设备、WOT2、目标构建和当前启动槽。检查与安装之间发布有变化时，重新提示确认，避免把已选版本替换成另一版。
2. 若差分描述匹配，读取当前槽的基线长度并计算摘要。校验失败或收益不足时选择全量。试点建议只有补丁不超过完整镜像的 **80%** 才发布。
3. 获取现有 OTA 写入互斥。以当前槽提供只读基线，以备用槽作为唯一写入目标。网络按块输入解码器，基线回调限制为签名长度内的 FLASH 读取，输出回调检查累计字节上限并调用 `esp_ota_write`。不将完整固件或补丁全部放进内存，不新增补丁存储分区。
4. 校验解码完结、实际补丁长度与摘要、输出镜像长度与摘要，然后调用 `esp_ota_end`。再按现有路径核对新版应用描述、项目名和构建指纹，记录试启动信息并调用 `esp_ota_set_boot_partition`。
5. 重启后沿用 EE05 现有启动与联网健康检查。通过后确认新版，无法确认则回滚。出厂槽、分区表、配置、板载应用和认主记录均不参与差分写入。 [ESP-IDF OTA 与回滚](https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/api-reference/system/ota.html)

签名、下载、基线读取、合成或写入失败时，中止本次备用槽写入并释放资源。连接可用且目标全量清单仍有效时，允许对同一版本回退全量一次。断网且无法恢复时保留当前版本，提示重试。首版中断后重新检查再下载，从补丁中间继续合成留待验证后扩展。

:::

## 回执与验收

::: details 检查版本、启动槽与下载回报

| 状态 | 用户看到什么 | 成功判据 |
| --- | --- | --- |
| 检查、可更新 | 目标版本和实际下载大小 | 下载方式已选，用户只确认一次。 |
| 下载和合成 | 差分按补丁网络字节显示进度，全量按全量字节显示 | 统计分母来自各自的签名长度。 |
| 校验、重启 | 正在校验、等待设备确认 | 下载齐全或写完备用槽时仍不显示完成。 |
| 自动回退全量 | 「小包更新未完成，正在下载完整固件」 | 切换进度分母，目标版本保持一致。 |
| 成功、回滚 | 显示实际运行版本 | 同一硬件 ID 报告目标构建已确认，或报告旧构建已恢复。 |

保留 USB 的百分比回执，并新增传输方式字段给安卓 0.2.6，服务端同时记录差分下载字节与回退事件。主机已验证合法补丁、损坏或截断和精确还原。EE05 真机验收覆盖设备菜单与安卓入口、关热点、合成中断电、故意未通过健康检查、自动全量回退，以及升级后读取原配置和板载应用。验收同时记录传输量、合成耗时和峰值内存。

发布顺序是先全量升级到支持差分的固件，再发布与该基线绑定的小改动测试版。最初的 0.5.27 → 0.5.28 只作为离线复现数据。完成这两轮真机验证后再开放日常差分分发。

:::

## 复现主机测量

::: details 查看复现命令

以已经发布的两份 EE05 应用镜像为输入，命令在临时目录中生成并还原补丁，打印字节数。它不上传文件，不启动 OTA。

```sh
uv run --no-project --with detools==0.53.1 python - baseline.bin target.bin <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
import detools
import hashlib
import sys

base, target = map(Path, sys.argv[1:])
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

with TemporaryDirectory() as directory:
    patch = Path(directory) / "patch.bin"
    restored = Path(directory) / "restored.bin"
    detools.create_patch_filenames(str(base), str(target), str(patch),
                                   compression="heatshrink", patch_type="sequential")
    detools.apply_patch_filenames(str(base), str(patch), str(restored))
    assert sha(restored) == sha(target)
    print("full:", target.stat().st_size, "patch:", patch.stat().st_size)
PY
```

:::

## 手机进度显示

EE05 通过 USB 状态回执提供实际接收字节和总字节。安卓显示传输方式、进度以及字节数。旧回执缺少总量时只显示百分比。

## 全量传输分项计时

::: details 查看各阶段耗时和上报方式

0.5.34 起，进度通过单项队列提交给低优先级任务，USB 的本地进度仍随写入刷新。验签阶段记录 `read_ms`（连接建立、读 HTTP 头和镜像）、`write_ms`（初始化写入、擦除和写 Flash）、`hash_ms`、`report_ms`（后台进度请求耗时）及 `elapsed_ms`（开始连接到最后一次写入）。后台上报可与传输重叠，不能加到总耗时上。

:::
