"""body sdk — 神经客户端 + 渲染 + 标准错误屏。

import 形态(安装或 bootstrap 后统一):
    from body import Body, BodyError      # 神经客户端
    from body.surface import Surface, rgb565
    from body.errors import show          # 标准错误屏
"""

from .client import Body, BodyError, crc16  # noqa: F401
from . import client, surface, errors  # noqa: F401
