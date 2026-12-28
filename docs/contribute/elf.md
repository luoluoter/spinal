# 开发板载 ELF

适合需要低延迟、独立于主机运行的设备交互。底座固件提供驱动、资源管理与 ELF 装载入口，应用通过板型提供的 ABI 使用这些能力。

## 从最小 App 开始

Watcher 的 `apps/watcher-message/` 展示了一个会定时上报消息的板载 App。LCD147 的 `apps/spectrum/board/` 演示如何在板上读取声音并绘制声谱。

1. 在板型文档查目标固件、槽位容量和 ABI。
2. 构建板级 ELF，用目标底座接受的发布密钥签名。
3. 用 `board_app` 或已接入的页面部署流程检查兼容性、安装和启动。
4. 读取实际运行状态，再停止应用，确认器官资源已交还。

改游戏逻辑通常只需要更新 ELF。改采样驱动、装载器或恢复入口需要更新底座。发布包记录目标板型、兼容值、发布序号和摘要；签名私钥留在发布环境。

## 从发布包到首屏

<PathSketch :steps="[
  ['app', '签名包', '板型与 ABI'],
  ['chip', '底座', '验签加载'],
  ['screen', '运行', '核对首屏']
]" />

::: details 生命周期与资源检查

<ol class="doc-flow" aria-label="板载应用的生命周期">
  <li><strong>1. 构建与签名</strong><span>匹配板型、底座 ABI 和目标设备接受的发布者</span></li>
  <li><strong>2. 安装</strong><span>写入暂存区，由板端验证摘要、签名及兼容性</span></li>
  <li><strong>3. 激活</strong><span>底座挂载 ELF 并分配声明的设备资源</span></li>
  <li><strong>4. 停止与释放</strong><span>读取状态，确认资源可交给下一个 App</span></li>
</ol>

:::

安装和激活分别验收。安装完成后，用 `board_app_report(organ_id)` 读取目标板当前运行状态，激活后再观察首屏或触摸反馈。控制超时后先查启动标识、App 代次和当前状态，再决定是否重试。

发布者授权以**目标板**的信任记录为准。使用板端信任查询核对公钥指纹和授权代次。细则见仓库 `port/ELF-APPS.md`，具体兼容条件见板型协议。[查看七彩声谱案例](../apps/)

## 通过应用仓分发 {#distribute-through-the-app-library}

::: details 签发、发布目录、取包和安装命令

1. 用 `app_publish.py publish` 将 ELF 打包为签名的 `<发布项 ID>.spinalapp`。填写目标板型、底座兼容值和递增的发布序号。
2. 用同一发布密钥运行 `app_publish.py index` 生成 `index.json`，与签名包一同放在 HTTPS 发布目录。把公钥指纹通过独立渠道交给部署者核对，部署者将来源和指纹写入本机的 `app-release-sources.json`。
3. 在应用仓浏览版本，或让 Agent 用 `app_release_list` 列出已验签的目录。用户选定后，`app_library_fetch` 带上所选发布序号。若版本变化，刷新目录并重新选择。
4. 取包后用 `app_library_check` 核对具体目标器官。用户确认设备和预检结果后，用返回的确认数据调用 `app_library_install`，再核对板端状态和首屏。

:::
