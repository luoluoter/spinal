# LCD147 触摸扳机

独立的板载游戏输入 App。应用 ID 为 4，MCP 名称为 `touch_trigger`。无线鼠标继续走原有的应用 ID 3。两个应用分别编译。LCD147 0.2.2 和 0.2.4 按应用编号独立存储，安装一个应用仍可保留另一个。早期共享槽固件需要先确认替换范围。

- 在启用此 App 的开发固件上，从共享画面长按 USR2 约 2.2 秒后松开，进入触摸扳机。也可通过 `lcd147_board_app` 激活 `touch_trigger`。
- 拿起 LCD147 横持，屏幕朝电脑。屏幕接近竖直时，转腕控制准星，触屏发送左键按下，松手释放。放平时停止指针移动并释放左键。放平期间按住屏幕，重新举起也需要松手再触碰。
- 普通鼠标可以同时连接电脑。姿态检测依据重力方向，适合平放桌面和举起对屏幕的用法。
- 短按 USR2 开关独立的灵敏度页。设置期间触摸只调滑轨，指针暂停。长按 USR1 至少 1 秒后松手退出并释放按键及显示资源。

## 构建与测试

使用 ESP-IDF 5.5.3 构建。旧固件需先 OTA 到单槽运行时。各 ELF 留在发布电脑上，按需安装其中一份。以下示例假设槽内发布号低于 2。

```sh
apps/lcd-pointer/board/build-release.sh build/lcd147-hid-slot /path/to/ota-public.der
python3 apps/lcd-pointer/board/install-slot.py LCD147_IP:7788 touch_trigger \
  build/lcd147-hid-slot/lcd_touch_trigger.app.elf --key /path/to/private.pem --release 2 --activate
```

[电脑端闪屏测速页](latency-test.html)显示左键按下和释放。测完整响应时间时，同一段高帧率视频要同时拍到手指碰屏和电脑屏幕变亮。
