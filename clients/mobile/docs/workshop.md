# 板载开发与离线验证

[返回手机工程](../README.md) · [当前操作指南](../../../docs/guide/mobile.md)

命令默认从 `clients/mobile/` 执行。

## EE05 墨水工坊（实验）

从手机节点进入墨水工坊，离线编辑并编译，再接 USB 核对、写入。Ink 是受限绘图语言，编译器直接产生 Xtensa 窗口 ABI 指令。首行指定底色，后续矩形按顺序覆盖，坐标从左上角起，单位为像素。

```text
paper white
rect 100 100 600 280 black
repeat 3 160 0 rect 200 180 80 120 white
```

- ELF 用 32 位 ET_DYN 和一个可执行段，接口为 EE05_CANVAS_ABI。上限 4096 B。仅使用月历或今日槽位。Android Keystore 的个人 P-256 密钥签发槽位清单，不能签发官方固件。设备侧认主、异主确认和版本防降级仍生效。卸载应用会丢失这把钥匙。首次安装使用手机当天的日期版本，已有版本则递增，可能需要等待更高版本才能换回官方应用。
- 整机固件由手机把代码链接到预编译运行库的 IROM 保留区，生成完整的 ESP32-S3 应用分区镜像。修改源码会改变机器码、版本及校验。手机端没有 GCC、任意 C/C++ 工程构建或 ESP-IDF 全量重编译。该镜像只供本地 USB 实验，不进入官方 OTA。写入前核对 USB 模式、版本、设备身份、分区表和已确认的 OTA 启动记录。不会刷 bootloader、分区表或 factory。
- 从正式版 0.5.30–0.5.36 或源码基座 0.5.36-rc1 的已确认 OTA 槽开始。原版固定串口后再写，保持供电至重启握手结束。本地版默认使用 USB，不提供云 OTA。回退时按住 B1 + B3 重启，启动后继续按至少三秒。回退仅切固件，已安装的 ELF 和认主记录不会还原。再次刷本地版前须回到支持的原版。USB 手选镜像将 0.5.36-rc1 排在 0.5.35 和 0.5.36 之间。该排序只用于固件，应用包仍核对完整版本。

### 复现离线验证

使用解压后的干净源码，在 ESP-IDF 5.5.3 环境中运行。公开运行库禁用云 OTA 和预置 Wi-Fi，不传 `BODY_OTA_PUBLIC_KEY_FILE` 或 `BODY_APP_RELEASE_PUBLIC_KEY_FILE`。设备仍能通过物理确认接受个人认主和个人签名。自托管者的密钥配置仅供自己的构建使用。不要将保留区尚未链接的构建直接刷机。

```sh
EE05_BUILD=$(mktemp -d)
idf.py -C ../../port/xiao_s3_ee05 -B "$EE05_BUILD" -DBODY_EE05_PHONE_SDK=ON -DPROJECT_VER=phone-sdk-only build
python3 tool/ee05_sdk.py "$EE05_BUILD"
flutter pub get --enforce-lockfile
dart tool/verify_ee05.dart /tmp/ink
flutter test
python -m esptool --chip esp32s3 image_info /tmp/ink/sample.bin
python3 tool/ee05_probe/extract.py /tmp/ink
cp /tmp/ink/sample.elf /tmp/ink/linked.bin tool/ee05_probe/main/
cd tool/ee05_probe
idf.py set-target esp32s3
idf.py build
cd build
python -m esptool --chip esp32s3 merge_bin --output flash.bin --fill-flash-size 4MB @flash_args
qemu-system-xtensa -machine esp32s3 -m 8M -nographic -drive file=flash.bin,if=mtd,format=raw -no-reboot
```

探针使用 EE05 工程已解析的 Espressif ELF loader，检查 ABI、帧缓冲边界和像素哈希，看到默认示例的 `PIXEL HASH 8c362785`、`IROM HASH 8c362785` 和 `TEST PASS` 后退出模拟器。Android debug 或 release 编译后在仓库根目录运行 `bash tests/ee05_owner/check.sh` 验证模拟 USB 协议。需要 JDK 21、OpenSSL 开发库和 org.json JAR。Gradle 缓存中没有 org.json 时，用 `BODY_JSON_JAR` 指定文件，版本和校验值见 [CI](../../../.github/workflows/ci.yml)。模拟器无法验收安卓密钥存储、OTG 重新枚举、墨水屏刷新或真机回退。

要用同一探针核对[像素猫](../../../examples/ee05_ink.md)，在新构建目录中把上面的 Dart 命令改为 `dart tool/verify_ee05.dart /tmp/ink --companion`，把探针的构建命令改为 `idf.py -DINK_COMPANION=ON build`。两个哈希都应为 `4c223b45`，对应仓库内的 800 × 480 参考图。重测默认示例时显式使用 `-DINK_COMPANION=OFF`。

## LCD147 光栅工坊

[手机操作与覆盖范围](../../../docs/guide/mobile.md#panel)。本地编译器复用时停槽 7 的 TST2 ABI，支持 `paper RRGGBB` 和最多 83 条 `rect x y w h RRGGBB`。每次调用通过板端填充和刷新函数绘制 320 × 172 静态图。固件必须声明时停槽并支持读取逐应用版本。

USB 写入前复核硬件地址、启动 ID、应用代次、固件构建摘要、授权代次、发布密钥、槽位版本与画稿摘要。未授权时可复制 `spinal-app-v1` 签名包。通过 `app_library_import` 导入后核对发布者，沿用设备所有者的授权流程。不要在公开仓库保存个人包。

### 离线复验

从手机目录执行。使用 JDK 21、Flutter 和 Android SDK。签名探针使用临时密钥，检查 Python 应用库能导入 Android 生成的包并拒绝元数据篡改。

```sh
python3 tool/bundle_canvas.py
flutter pub get
flutter test
flutter build apk --debug --target-platform android-arm64
python3 tool/lcd147/check_share.py
```

加载 ESP-IDF 5.5.3，先构建 LCD147 基座以解析 ELF loader 依赖。在工具链和 Espressif QEMU 可用的环境中执行下面的命令。出现 `LCD147 PANEL PASS` 代表 ABI、启动、按键和刷新请求通过，按 Ctrl+A 再按 X 退出。

```sh
dart tool/lcd147/verify.dart
dart tool/lcd147/sample.dart tool/lcd147/probe/main/sample.elf
cd tool/lcd147/probe
idf.py build
cd build
python -m esptool --chip esp32s3 merge_bin --output flash.bin --fill-flash-size 4MB @flash_args
qemu-system-xtensa -machine esp32s3 -m 8M -nographic -drive file=flash.bin,if=mtd,format=raw -no-reboot
```

## 多器官接入与复用原工程

```mermaid
flowchart LR
  UI[设备星系] --> USB[Android USB 会话]
  USB --> Driver[可信板型和协议定义]
  USB --> Desc[设备说明书和实时回报]
  UI --> Catalog[按器官类型查询签名目录]
  Catalog --> Publish[app_publish.py 签发的包]
  Build[现有 ESP-IDF 工程] --> Publish
```

手机持有单路 USB 连接。设备说明书的板型、应用键、编号、容量和权限受本地驱动约束。旧版不回复说明书时使用兼容配置。云端候选按类型和应用键隔离，写入前核对固件、启动 ID、清单代次及已签名制品摘要。新板型复用相同协议时在 OrganDescriptor 注册兼容配置，在 OfficialApps 配置信任来源，复用地图和安装流程。新传输协议仍需适配驱动。设备不能通过说明书添加受信任的发布者。

在已加载 ESP-IDF 5.5.3 的开发机上，从仓库根目录运行以下命令。使用可信工程，签名密钥只留在签发机。目标镜像是设备对应的应用分区 bin，用于提取兼容标识。示例的发布序号需高于已安装版本。

```sh
python3 clients/mobile/tool/board_workspace.py ee05 today --image "$EE05_IMAGE" --build-dir "$HOME/.cache/body-build" --personal "$HOME/.config/body/personal" --release 2026121401 --out my-today.spinalapp
python3 clients/mobile/tool/board_workspace.py lcd147 time_stop --image "$LCD_IMAGE" --build-dir "$HOME/.cache/body-build" --personal "$HOME/.config/body/personal" --release 2026121402 --out my-time-stop.spinalapp
```

个人签发不赋予官方身份。EE05 按认主流程处理。LCD147 个人包需要通过电脑端授权对应的发布者。当前手机本地绘图编译和主机 ESP-IDF 构建是两条不同路径，手机尚不能离线运行完整 C 工程。
