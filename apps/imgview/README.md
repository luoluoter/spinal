# LCD147 触摸看图

浏览器里打开已有图片，调整裁剪和旋转，然后在 LCD147 查看。入口是 `imgview.py`，`gestures.py` 处理手势。

从仓库根目录连接已经启动的模拟器。

```sh
python3 apps/imgview/imgview.py "$IMAGE" --sim 127.0.0.1:7791
```

真机直连时，在持有 LCD147 串口的主机上运行。

```sh
python3 apps/imgview/imgview.py "$IMAGE" --serial "$LCD147_PORT"
```

打开浏览器的 `http://127.0.0.1:8411`，调整画面并查看屏幕结果。用 Ctrl+C 退出并释放连接。设备由其他进程接管时，先协调所有者。维护与复测遵循 [应用 Skill](../../skills/spinal-apps/SKILL.md)。

需要设备断开后自动重连时，可运行 `apps/imgview/run.sh "$IMAGE" "$LCD147_PORT"`，也可由服务管理器设置 `SPINAL_IMGVIEW_IMAGE` 和 `SPINAL_IMGVIEW_SERIAL`。图片路径和串口由当前用户或部署决定。
