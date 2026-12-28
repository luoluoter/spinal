# 第一次虚拟屏调用

先看效果请用[免安装试玩](../guide/quickstart)。下方示例供开发者用 Python 编写自己的虚拟屏应用。

<PathSketch :steps="[
  ['brain', '应用', 'hello.py'],
  ['net', '发现与调用', '脊髓 MCP'],
  ['chip', '虚拟屏', 'panel.png']
]" />

在源码根目录打开终端，装有 uv 即可运行。首次运行会下载 Python 依赖。

```sh
uv run --python 3.12 --no-project --with '.[service,mcp]' examples/first_signal.py
```

看到 `responded` 后，打开同一行末尾的图片。下图来自示例的实际输出。

![三条连线与 Hello, Spinal! 文字](../assets/first-signal.png)

## 亲手改一次

1. 在 `templates/app/hello.py` 把问候语改成 `My first organ`，再运行上面的命令。
2. 检查新图片上的文字。把目标换成不存在的器官，应用应在写入之前停止。
3. 进入 `templates/organ/panel.py` 查看输入限制。模拟屏只接受 1 到 24 个可打印 ASCII 字符。

::: details 这里验证了什么？
示例创建临时海马体，在进程内启动 MCP 会话，查询能力、发送指令、比对请求编号与器官身份，最后读取 PNG 校验尺寸和中心像素。退出后删除临时登记，只留下临时结果图片。无需使用真实设备、个人凭据或后台服务。

接入真实设备前，阅读[硬件接入](./hardware)、[宿主应用](./host-app)或[板载 ELF](./elf)。实际显示效果仍需在设备上验收。
:::

[查看代码地图](./codebase) · [核对版本](../reference/compatibility)
