# Python SDK

设备驱动和直连应用通过 Body 打开会话，按 HELLO 尺寸与能力发送画布并读取输入事件。Agent 通过脊髓使用已接管的设备。

## 五分钟上手

```python
from body import Body
from body.surface import Surface, rgb565

b = Body()
devid, fw, w, h, codecs = b.connect(ip)          # HELLO/caps 能力协商
s = Surface(w, h)                                 # 宿主帧缓冲,存储即线格式
s.fill(0, 0, w, h, rgb565(216, 168, 87))
b.drain_rets(b.canvas(0, 0, w, s.h, s.rect_bytes(0, 0, w, h)))   # 全屏上屏
x, y, phase = b.wait_touch()                      # 事件输入(0 down/1 move/2 up)
```
