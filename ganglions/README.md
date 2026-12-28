# 神经节

| 部署 | 接入方式 | 入口 |
| --- | --- | --- |
| 局域网有线 | LAN 主机暴露本地能力 | [用户服务](lan/spinal-ganglion.service) |
| LAN + WLAN | 双网卡主机连接独立设备网络，按需转发服务 | 复用同一[探测代理](../spinal-cord/runtime/ganglion_agent.py)，无需开启 IP 转发 |
| 公网 | 提供受控中继、设备授权、撤销和签名服务 | [服务](cloud/watcher_signer.py) · [授权](cloud/relay_access.py) |
| 仅分发 | 静态 HTTPS 托管签名清单与包，设备主动拉取 | [配置](../docs/contribute/advanced.md) |

局域网代理只监听用户 Unix 套接字。[安装与登记](../spinal-cord/README.md)由本地 Agent 执行。公网服务按实例保管数据库、密钥和证书。静态分发不能远程下发实时指令。

局域网代理默认只回答探测。要让控制端断线后屏幕仍能按约定动作，先在神经节主机运行脊髓，再启用[神经节就地执行](../spinal-cord/README.md#神经节就地执行)。用 `python3 examples/ganglion_demo.py` 可在本机用两个进程和虚拟屏体验。
