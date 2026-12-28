# 开发宿主 App

宿主 App 适合多器官编排、浏览器界面或需要主机算力的任务。一个完整应用应知道用哪些能力、如何判断完成，以及退出时怎么归还器官。

## 把一个做过的流程保存成 App {#save-a-workflow}

当用户说「把刚才的流程保存起来」，Agent 可以把输入、设备角色、操作步骤和验收条件保存为一个流程 App。以「把商品价格显示在屏幕上」为例，下面是传给 `workflow_app_save` 的参数。

::: details 查看保存货架价格的 JSON 示例

```json
{
  "app_id": "shelf-display",
  "expected_revision": 0,
  "workflow": {
    "name": "显示货架价格",
    "purpose": "把用户确认的价格显示到货架价签",
    "inputs": {"product": "商品名称", "price": "人民币单价"},
    "slots": {"screen": {"kind": "ee05"}},
    "steps": [
      {"action": "用确认的商品与价格更新屏幕", "verify": "核对刷新票据和完成状态"}
    ]
  }
}
```

:::

<PathSketch :steps="[
  ['app', '保存', '取得修订号'],
  ['net', '预检', '绑定器官'],
  ['check', '执行', '核对回执']
]" />

::: details 执行、中断重试和归档接口

<ol class="doc-flow" aria-label="宿主流程 App 生命周期">
  <li><strong>保存</strong><span>取得 App ID 和修订号。</span></li>
  <li><strong>预检</strong><span>检查当前可用的设备，确认后绑定本次运行。</span></li>
  <li><strong>执行与核对</strong><span>用设备回执确认每一步。中断后读原运行状态。</span></li>
  <li><strong>修改或归档</strong><span>用清单返回的当前修订号保存变更。</span></li>
</ol>

首次运行时，用 `workflow_app_prepare` 和空的 `bindings` 获取候选。用户确认屏幕后，再传 `{"screen":"实际器官ID"}` 预检一次。需要跟踪中断和重试时，用 `workflow_run_start` 建立本轮记录，按步骤调用具体的设备工具，并用 `workflow_run_report` 记录核对结果。保存流程本身不会发送设备动作。

`workflow_app_list` 列出定义和修订号。修改时提交新的完整定义和当前修订号，归档时传当前定义、修订号与 `archived: true`。需要将代码安装在板卡上独立运行时，请参考[板载 ELF](./elf)。

:::

## 以电子价签为例

1. 查找在线的墨水屏实例。
2. 根据用户给出的名称和价格生成价签。
3. 用 `ee05_display` 发送到选定实例，并核对刷新完成回执。

参考源码位于 `apps/price-tag/`。常见的同类场景还有相机取图后显示到屏幕、麦克风录音后交给转写器官。

## 提交前验证

用当前 MCP 工具清单确认参数；测试目标离线或被占用时的反馈。持续交互需要专用信号流时，复用持有设备连接的运行时，并验证关闭 App 后其他任务能继续使用该设备。

## 从本地预览到设备验收

在仓库根目录用价签渲染器生成一张 PNG，需要 Python 和 Pillow。

```sh
python3 apps/price-tag/render.py 冰美式 15.90 /tmp/body-price-tag.png
```

打开 PNG 核对文字和排版。随后在 Agent 中加载 `skills/price-tag/SKILL.md`，选择实际登记的 EE05 并刷新。保留这次刷新票据，把票据中的状态与实体屏幕上的价格对照。

做一个同类 App 时，用 App 自己的目录保存流程和验收示例。由共享 MCP 发现并调用设备。持续交互的 App 还要写清楚谁持有连接、退出时归还什么，以及信号流断开后用户能看到什么。
