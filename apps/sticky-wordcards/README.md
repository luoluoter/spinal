# Sticky 单词卡

适用于 800×480 的 reTerminal Sticky。左上角菜单选择小学、初中、大学四级或大学六级。点正文或眼睛图标翻面，下栏箭头和物理上、下键翻页，确认键翻面。顶栏柱状图图标进入当前词库的近七天翻看曲线和完成比例饼图，点「返回」回到词卡。曲线按 UTC+8 自然日对翻过的单词去重，完成比例按总共翻过的不同词计算。真实进度写入机身 NVS，首次打开可看到标记为「示例」的图表；第一次翻看释义后使用真实数据。清除只影响当前词库，需再次确认，确认后显示空进度。

`decks.tsv` 提供四组各 12 张示例卡，包含英式 IPA、中文释义和短语。状态栏在支持状态回传的底座上显示电量，Wi-Fi 和蓝牙在当前 USB 模式下显示未连接。
字形使用 [Noto Sans SC](assets/OFL.txt) 和 [Noto Sans](assets/OFL-NotoSans.txt)。用官方可变字体和 Pillow 运行 `python apps/sticky-wordcards/assets/generate.py /path/to/NotoSansSC.ttf /path/to/NotoSans.ttf` 更新字形。

## 独立发布

1. 构建 `idf.py -C apps/sticky-wordcards elf`，产物为 `build/sticky_wordcards.app.elf`。
2. 用 `board_app_report` 查看目标器官，取目标底座的 `firmware_sha256`。签名清单与固件身份一起写入发行包。

   ```sh
   python spinal-cord/runtime/app_publish.py publish \
     --kind sticky --app wordcards --id sticky-wordcards --release 6 \
     --firmware "$FIRMWARE_SHA256" --name "Sticky 单词卡" \
     --description "四级、大学、六级词卡" \
     --elf apps/sticky-wordcards/build/sticky_wordcards.app.elf \
     --key "$RELEASE_KEY" --out sticky-wordcards.spinalapp
   ```

3. 导入本地 App 库，选择 Sticky 目标并通过兼容检查后安装。板载 App 编号 48，安装上限 64 KiB。启动、停止和更新均走共用板载 App 操作，更新前先停止应用。


## 机身词库

四组示例卡作为无词库时的回退。完整词库由 `assets/pack.py <四组TSV目录> <NotoSansSC.ttf> <NotoSans.ttf> <词库.bin>` 打包到 `vocabulary` 数据分区。词库目录内的文件分别为「小学」「初中」「大学四级」「大学六级」加 `.tsv`，字段使用 `word`、`ipa_raw`、`definition` 和可选的 `phrase`。缺少音标或短语的词条显示「数据源不足无法提供」。首次写入需使用含 `vocabulary` 的 Sticky 分区表。

本次机身导入基于 [vocab-wordbank 固定版本](https://github.com/C3H3-AI/vocab-wordbank/tree/44ec15fdc3e90e969864478184b2f8f68e4e7207)，沿用其小学、初中、四级和六级分组；上游 README 记录了教材整理和考试词表来源。词库包和 ELF 独立构建。
