# 协议参考

一次设备调用可能经过三种接口。先找你正在开发的那一层，再看对应契约。

<PathSketch :steps="[
  ['pc', 'Agent', 'MCP'],
  ['net', '适配器', '能力契约'],
  ['chip', '设备', '板型协议']
]" />

::: details 三层接口与规范文件

| 谁和谁通信 | 接口 | 用它做什么 | 仓库规范 |
| --- | --- | --- | --- |
| Agent ↔ 脊髓 | MCP，当前本地入口为 Streamable HTTP `/mcp` | 发现器官、查询能力、调用工具 | `spinal-cord/README.md` |
| 脊髓 ↔ 适配器 | 器官能力 HTTP 契约 | 声明能力，把参数传给原厂设备或服务 | `spinal-cord/CAPABILITY-CONTRACT.md` |
| 宿主连接所有者 ↔ 底座 | Body 设备协议与板型传输 | 探测、传输、板载 App 管理 | `core/PROTOCOL.md` 和对应板型的 `PROTOCOL.md` |

:::

<span id="mcp-层-·-先发现-再调用" aria-hidden="true"></span>

## MCP 层 · 先发现，再调用 {#mcp-interface}

Agent 用 `list_organs` 找器官实例，用 `list_capabilities` 查能力。器官是具体实例，例如某台相机，能力是可以做的事，例如 `camera.capture@1`。调用前读取当前 MCP 工具的参数定义。

### 器官与执行回执 {#organ-contract}

**未确认时先读回状态，禁止直接重发写操作。** 收到回执后，屏幕、声音和动作仍需现场核对。

::: details 实例结构、执行阶段与安装确认字段

`list_organs` 和主动扫描提供 `organ_profiles`。同一逻辑 ID 的连接分别保留，原有的 `devices`、`capability_organs`、`gateway_organs`、`organ_routes` 仍可使用。未登记的 USB 线索留在设备列表。以下为示例节选。

```json
{
  "organ_id": "panel",
  "kind": "lcd147",
  "connections": [{"via": "relay", "owner": "pi", "transport": "USB", "state": "ready"}],
  "capabilities": []
}
```

- `device`、`relay`、`adapter`、`gateway` 表示不同连接来源。`observation` 只表示远端看到了设备。板型说明 `device_features` 供人阅读。只有适配器声明的能力进入 `capabilities`，列表为空时仍可能有板型专用工具。
- `invoke_capability`、`board_app` 写操作、应用库安装和授权变更保留原字段，另返回 `execution`，含 `request_id`、`organ_id`、`operation` 和 `stage`。旧服务可能没有该字段。请求 ID 用于关联回执，不提供重复提交保护。
- `submitted` 表示异步任务已提交，继续查 `capability_job`。`responded` 表示能力响应通过校验，业务结果见 `output`。`applied` 表示板端确认操作，`verified` 表示授权或单次安装经过回读。`unconfirmed` 或连接异常时先读状态，禁止直接重发写操作。物理显示、声音和动作需单独验收。
- `app_library_check` 产生的 `confirmation` 原样传回 `app_library_install`。其中包含目录项、板型、应用、替换范围、固件、内容摘要、发布序号、启动 ID 和代次。第三方包还绑定授权证据。跨版本保留的旧确认需要重新预检。

:::

### 例子 · 用已登记的相机拍一张新照片 {#capture-example}

::: details 查看拍照调用和回执示例

<ol class="doc-flow" aria-label="从器官发现到收到照片">
  <li><strong>选中相机</strong><span>在 list_organs 中核对用户选的是哪一台。</span></li>
  <li><strong>发起取图</strong><span>用相机的器官 ID 调用 camera_snapshot。</span></li>
  <li><strong>核对结果</strong><span>确认工具返回一张能解码的 JPEG。</span></li>
</ol>

传给 MCP 工具的参数如下。示例 ID `shelf-camera` 要换成设备清单中的实际 ID。设 `max_age_ms` 为 0 请求新取图。

```json
{
  "organ_id": "shelf-camera",
  "max_age_ms": 0
}
```

通过能力列表发现的相机也可以用 `invoke_capability`。例如已声明 `camera.capture@1` 的本机 Mac 相机，调用参数为 `{"organ_id":"mac-camera","capability":"camera.capture@1","arguments":{}}`。这条路径返回结构化的 `output`，其中包含 JPEG 的 Base64 数据和图像尺寸。设备出现在清单、适配器声明可用、取图返回有效内容，是三条不同的观测。

:::

<span id="适配器层-·-声明与执行" aria-hidden="true"></span>

## 适配器层 · 声明与执行 {#adapter-interface}

::: details 查询、调用和异步作业端点

| 端点 | 实现要点 |
| --- | --- |
| `GET /v1/describe` | 返回能力名称、版本、输入输出 schema、大小上限、超时和可用状态。 |
| `POST /v1/invoke` | 解析请求，调用真实设备或后端。回传请求 ID 和结果，失败时给出如 `offline`、`timeout` 的稳定错误码。 |
| `GET /v1/jobs/{job_id}` | 对声明为作业的能力返回进度和终态。重复提交同一个请求 ID 时，返回原作业。 |

:::

<span id="设备层-·-帧如何通过字节流" aria-hidden="true"></span>

## 设备层 · 帧如何通过字节流 {#device-interface}

<ol class="doc-flow" aria-label="Body 设备帧的字段顺序">
  <li><strong>魔数</strong><span>2 字节，bo</span></li>
  <li><strong>版本和类型</strong><span>各 1 字节，区分 EVENT、CMD、RET</span></li>
  <li><strong>长度</strong><span>2 字节，小端</span></li>
  <li><strong>载荷</strong><span>最多 4096 字节</span></li>
  <li><strong>CRC16</strong><span>2 字节，覆盖前面所有字段</span></li>
</ol>

USB 或 TCP 接收可能把一帧拆成多段，也可能一次带回多帧，接收端按规范重组并校验。做板端存活验证时，`PROBE_ACK` 必须在当前连接与时限内回显本次挑战。读到存活回执之后，还需分别检查身份、协议兼容性和操作结果。

用 `spinal_protocol_info` 查看主机期望的设备协议版本。设备协议版本、帧头编码版本、板型固件版本各自独立。调试板载 App 时，下一步看[板载 ELF 开发](../contribute/elf)。
