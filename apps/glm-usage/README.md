# GLM 用量看板 · EE05

对 Agent 说「把我的 GLM 用量显示到 EE05」。单色 HUD 用分段仪表显示 5 小时与周剩余额度，下方按小时绘制近 24 小时的 Token 用量和模型调用次数。空缺时段留白，零值保留短刻度。显示与统计时间按北京时间。

先按[应用 Skill](../../skills/spinal-apps/SKILL.md)用 `list_organs` 找到在线 EE05。在运行 Python 客户端的主机上准备 Pillow 与 MCP 客户端（见根项目的 `mcp` 可选依赖）。macOS 默认使用系统中文字体，Linux 默认使用 Noto CJK，也可用 `--font` 指定字体文件。

在 macOS 钥匙串交互录入 Coding Plan API Key。其他平台可通过进程环境提供 `GLM_USAGE_API_KEY`。

```sh
security add-generic-password -U -s org.body.glm-usage.bigmodel -a coding-plan -w
python apps/glm-usage/dashboard.py --organ-id 'EE05 器官 ID'
```

程序查询智谱接口，将 800×480 的单色 PNG 通过现有脊髓 MCP 的 `ee05_display` 下发，并检查刷新回执。用 `--preview dashboard.png` 生成预览，可在刷屏前检查排版。

定时任务建议每 15 分钟运行一次，附加 `--state <本地状态文件>`。相同画面保留上一帧，额度接口失败时也保留上一帧。状态文件只记已确认显示的画面摘要，省略 `--state` 可手动刷新。释放屏幕给其他应用时先停掉定时任务。

## 真机验证

通过脊髓 MCP 发送看板，收到 `refresh=complete` 后读回同一刷新票据，现场核对屏幕文字和额度。定时任务应跳过内容未变化的刷新。

[智谱官方用量插件](https://github.com/zai-org/zai-coding-plugins/blob/main/plugins/glm-plan-usage/README.md) · [ZCode 额度接口说明](https://github.com/zai-org/ZCode/blob/main/docs/coding-plan-quota-remaining-api.md)
