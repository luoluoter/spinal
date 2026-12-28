# 一只墨水猫 · An e-paper cat for EE05

![EE05 墨水猫预览 · Expected 800 × 480 frame](companion.png)

在 macOS 或 Linux 上，从仓库根目录运行。准备 Python 3.12 虚拟环境、OpenSSL 命令和 Flutter 3.50.2（含 Dart）。首次联网准备依赖，已有 SDK 的环境通常已包含 Pillow。

Use a Python 3.12 virtual environment, the OpenSSL CLI and Flutter 3.50.2 (includes Dart) on macOS or Linux. Run once from the repository root with internet access.

```sh
python3 -m pip install Pillow
(cd clients/mobile && flutter pub get --enforce-lockfile)
```

随后可以断网运行。打开输出中的 `preview.png`，会看到一只卷尾黑猫和一颗爱心。

Now run offline. Open the printed `preview.png` path to see a black cat with a curled tail and a floating heart.

```sh
python3 examples/ee05_ink.py
```

| 输出 | What it verifies |
| --- | --- |
| `preview.png` | 800 × 480 黑白预览。Rendered from the [client compiler](../clients/mobile/lib/compiler/ee05_compiler.dart) drawing commands. |
| `drawing.elf` | 同一次编译生成的裸 ELF。Unsigned Xtensa program from the same compilation. |
| `Signed and verified` | 用临时身份签名、验签，模拟同主 EE05 的空槽预检。The [app library](../spinal-cord/runtime/app_library.py) checks a signed package against the [source firmware version](../port/xiao_s3_ee05/version.txt) and an empty `today` slot (37). |

只在系统临时目录保留预览和 ELF。签名密钥与包用完即删，不访问海马体或设备。No profile or hardware access. Only the PNG and ELF remain in a temporary folder. This does not run the ELF on a board.

[ESP32-S3 模拟器探针](../clients/mobile/docs/workshop.md#复现离线验证)还可以运行 ELF 和整机镜像中的绘图代码。未修改的像素猫两次都应输出 `4c223b45`。The optional ESP32-S3 probe checks both renderers against the reference frame.

## 让 Agent 改一笔 · Customize it

> 把 [companion.ink](companion.ink) 复制到我的[个人应用项目](../skills/spinal-apps/SKILL.md)，把爱心改成月牙。用 `python3 examples/ee05_ink.py <副本路径>` 重新编译，给我看预览，暂不部署。

> Copy [companion.ink](companion.ink) into my [personal app project](../skills/spinal-apps/SKILL.md). Turn the heart into a crescent. Run `python3 examples/ee05_ink.py <path-to-copy>` and show me the preview. Stop before deployment.

## 真机验收 · On a real EE05

准备好实测时，在 [Mac 客户端](../clients/mobile/README.md) 依次点「Pi 大脑 → EE05 画稿 → 从模板开始 → 编辑画稿」，粘贴已核对的 `.ink` 源码。点「部署到」核对设备、固件和主人，优先选空的「今日大字日历」槽。占用时安装将覆盖原应用。确认后点「部署并运行」，按提示完成认主或单次授权，核对屏幕和预览。

For hardware acceptance, paste the reviewed `.ink` source into the [Mac client](../clients/mobile/README.md) Pi drawing editor. Verify the target, firmware and owner. Prefer an empty `today` slot. Installing over an occupied slot replaces its app. Deploy and run with the Mac identity, follow any on-device prompt and compare the display with the preview.
