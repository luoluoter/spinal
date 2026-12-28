# 本机推理适配器

把同一主机上的转写和视觉服务包装成脊髓器官。适配器在 Linux 主机运行，模型服务继续监听本机。开发者可用任意语言实现 [器官能力协议](../../spinal-cord/CAPABILITY-CONTRACT.md)。

1. 安装 Python 3.10+ 和 `jsonschema>=4`。准备能被脊髓校验的 TLS 证书，证书 SAN 包含监听 IP。给适配器生成独立随机令牌。
2. 写本地配置。下面使用文档示例地址。请把两处 `host` 换成同一台适配器主机的实际地址，端口和模型名也要与后端一致。

```json
{
  "host": "192.0.2.20",
  "port": 8135,
  "name": "本机推理",
  "cert": "/path/to/cert.pem",
  "key": "/path/to/key.pem",
  "token": "替换为独立随机令牌",
  "stt": {"port": 8000, "model": "Systran/faster-whisper-base.en"},
  "vlm": {"port": 11434, "model": "llava-llama3:latest"}
}
```

3. 用运行环境的 Python 执行 `python adapters/local-inference/server.py /path/to/config.json`。Linux 常驻可交给 systemd。
4. 在脊髓 `--settings` 同目录的 `adapter-sources.json` 登记地址及信任信息。重启后从 CLI 或 MCP 调用 `list_capabilities`。下面的证书路径是脊髓主机上的 CA 或受信任证书。

```json
{
  "my-inference": {
    "host": "192.0.2.20",
    "port": 8135,
    "gateway": "我的主机",
    "cert": "/path/to/trusted-ca.pem",
    "token": "与适配器配置一致"
  }
}
```

Agent 通过 `invoke_capability` 传 `organ_id`、`capability` 和符合声明的 `arguments`。STT 接收限长 WAV，VLM 接收 JPEG 或 PNG 及问题。适配器同时只受理一项推理，忙时提示等待，其他直接调用上游的应用应自行协调。

## 可选图像生成

在配置中增加 `"image": {"port":8188,"model":"sd_xl_base_1.0.safetensors","jobs_db":"/path/to/jobs.sqlite"}`，运行已安装对应 checkpoint 的 ComfyUI。发布能力 `image.generate@1`，输入只收 `prompt` 和 `seed`。提交后调用脊髓 `capability_job` 查询结果。Agent 重试提交时沿用原来的 `request_id` 和参数，可取回同一个作业 ID。SQLite 留存请求 ID 和记账信息，ComfyUI 维护图像文件与上游历史。若上游状态遗失，返回 `unknown`，保留原 ID 以避免重复生成。

图像作业在 ComfyUI 队列运行期间，适配器的其他推理请求返回 `busy`。该约束作用于这个适配器的入口，直接访问上游的应用需要自行协调。
