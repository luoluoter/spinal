# 我的应用和官方应用

想改一份月历？直接告诉 Agent「把官方月历复制成我的月历，加上值班提醒。先给我预览，别动设备。」以后说「改我的月历」，它就能接着改这份副本。

<PathSketch :steps="[
  ['brain', '官方月历', '只读取源码'],
  ['pc', '我的月历', '在个人目录修改'],
  ['chip', '安装到器官', '核对目标和槽位']
]" />

**两份源码可以并存。** 如果两份应用使用同一个硬件槽，安装时可能替换板上已有的应用。安装前请 Agent 说明当前版本、目标版本、发布者和会被替换的内容。

| 你要做的事 | Agent 怎么处理 |
| --- | --- |
| 查看我的应用 | 用 `app_project_list` 区分个人和官方源码，用 `app_library_list` 查看本机应用包 |
| 自己做一个 | 在海马体的 `app-projects/` 新建项目，代码、素材和构建文件都留在本地 |
| 跟进官方改动 | 比较复制时记录的源码摘要。想采用新版时，新建另一份副本，核对差异后合并 |
| 更新官方应用 | 通过 `app_release_list` 查看签名目录，选定版本再取包。检查签名、适配板型及可用槽位后安装 |
| 给别人使用 | 单独评审源码和素材许可，或分享签名的 `.spinalapp`。只给对方需要的内容，私钥留在签发端 |

## 给 Agent 和开发者

在完整源码根目录执行。Git 版本复制当前提交的源码，下载的 ZIP 请使用干净的解压目录。项目同名时，`official:ee05-calendar` 与 `personal:ee05-calendar` 分开显示。

```sh
python3 spinal-cord/runtime/app_projects.py new my-calendar --from ee05-calendar --name 我的月历
python3 spinal-cord/runtime/app_projects.py path my-calendar
python3 spinal-cord/runtime/app_projects.py status my-calendar
```

省略 `--from` 可建空白项目。`status` 比较当前框架里的官方源码和复制起点，不联网，也不会合并文件。副本沿用原有 SDK、工具链和许可要求。项目中引用框架相对路径的构建脚本需要一起调整。

换电脑优先用[海马体私密备份](../reference/architecture#hippocampus)，个人源码和隐藏的 `.spinal-project.json` 都会保留。普通迁移 JSON 只带可移植登记、流程和应用包。同一项目只恢复到不存在的目录。也可在个人项目内自行使用私有版本库。

## 维护官方应用

经审核的公开源码放在 `apps/<id>/` 并在 `apps/projects.json` 登记，更新使用说明和兼容矩阵。发布板载包时按板型和槽位维护递增的发布号，再签发应用包与目录。源码合入不会触发安装。签名包沿用原发布者身份，不同发布者使用不同的应用包 ID。详见[板载应用开发](../contribute/elf)。
