---
name: otter-post
description: 安装并运行水獭邮局，把真实任务进展显示在电脑、LCD147 和 EE05。
---
用户说「帮我启动水獭邮局」时执行以下步骤。第一次安装使用用户给的仓库地址，已有 checkout 时复用。仓库地址和读权限由项目维护者提供。安装后本 Skill 在 skills/otter-post。

1. 在仓库根目录运行 `python3 apps/pet/start.py`。首次启动需要 Python 3.10+ 或 uv。启动器可以自动调用 uv 使用 Python 3.12，也可手动运行 `uv run --no-project --python 3.12 apps/pet/start.py`。安装器会复用兼容的本机脊髓，或者创建隔离环境并启动 CLI 服务。
2. 打开返回的 URL。LCD147 通过数据线直接连接运行脊髓的主机，兼容 USB 固件握手后自动加入。设备通电但未识别时，先检查数据线与固件通道。LCD147 的恢复及刷写入口在 port/xiao_s3_lcd147/README.md。先按页面列出的器官 ID 确认各块屏的左右位置。缺失的 LCD 显示为模拟视口；EE05 使用支持刷新回执的 HELLO fw ≥ 2 固件，只有确认可用才会收到看板。既有远端 EE05 网关也可使用。
3. 把真实任务状态交给水獭。用下列命令更新任务，summary 写当前实际进度、完成结果或需要用户做的一件事：

```sh
python3 spinal-cord/command.py pet_task '{"state":"running","summary":"正在检查设备连接"}'
python3 spinal-cord/command.py pet_task '{"state":"completed","summary":"设备检查结束，结果已保存在报告里"}'
```

4. 验收页面在走路、信箱留有真实摘要，实体 LCD 有实际帧回执。EE05 只在送信完成时刷新一次。设备缺失时可以继续在电脑上运行，报告哪些输出是模拟或未确认。

求助时发布 `blocked`，页面送达后用户可点「已处理，通知 Agent」。用 `pet_status` 读取回应，再核对设备或任务实际状态后继续。
