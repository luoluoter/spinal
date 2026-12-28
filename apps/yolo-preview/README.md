# 对象检测 App

复用图传的 XIAO Cam、TCP 转发和 LCD147 取景器 ELF。普通图传原样发送 JPEG。对象检测在 GPU 宿主上对 LCD 可见的 320×172 区域运行 YOLO，画出目标框和置信度，再编码成接收器可读的 QVGA JPEG。

GPU 宿主需要支持 CUDA 的 PyTorch、Ultralytics、Pillow、pyserial 和本地可信 YOLO 权重。先启动独立的推理进程。服务仅监听宿主机回环地址，USB 中继在对象检测模式下调用它。

```sh
python3 apps/yolo-preview/detector.py --weights "$YOLO_WEIGHTS" --device 0

# 在另一个终端启动图传中继
printf raw > "$MODE_FILE"
python3 apps/yolo-preview/run.py --detector-port 8092 \
  --mode-file "$MODE_FILE" --stats-file "$STATS_FILE" \
  "$CAMERA_PORT" --bind "$HOST_IP" --peer "$RECEIVER_SOURCE_IP" --token-file "$PAIR_TOKEN"
```

在 Mac 脊髓本地的 `camera-preview.json` 中配置 `detector.host`（SSH 目标）、`detector.host_node`（拓扑中的宿主节点 ID）、`detector.port`（默认运行示例为 8092）、`detector.mode_file` 与 `detector.stats_file`（GPU 宿主绝对路径）。主动扫描通过 `/health` 核验 YOLO 器官，检测模式收到新推理结果且 LCD 提交帧继续增长时点亮它。页面的「普通图传」与「对象检测」只切换已经配置的会话。切换时释放并重新取得 LCD 显示权，两个工作流复用同一个取景器 ELF。

验收时用已知含目标的样本确认检测，再切普通图传 → 对象检测 → 普通图传，核对 LCD 的应用代次、上屏计数与检测计数。实时场景也允许 0 个符合置信度阈值的目标。

## 独立 MCP 调用

只运行 `detector.py` 即可处理单张 JPEG。把下列配置写入脊髓设置同目录的 `yolo-organ.json`，将宿主、拓扑 ID 和端口替换为用户实际配置。已配置图传的旧安装可以直接沿用 `camera-preview.json` 中的 `detector` 配置。

```json
{"host":"你的 SSH 宿主","host_node":"host:宿主地址","port":8092}
```

重载脊髓后，调用 `list_capabilities` 查找 `yolo-detector`，用 `invoke_capability` 调用 `vision.detect@1`，输入 `{"jpeg_base64":"..."}`。JPEG 最大 256 KiB 和 4,194,304 像素。输出含 `width`、`height` 和 `detections`，每个目标有 `label`、`confidence` 和原图像素框 `box=[x1,y1,x2,y2]`。扫描会经已配置的 SSH 宿主核验回环健康接口。
