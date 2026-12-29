# 签发与分发

[返回手机工程](../README.md) · [当前操作指南](../../../docs/guide/mobile.md)

命令默认从 `clients/mobile/` 执行。

<a id="preview"></a>
## 独立试玩包

「Spinal 试玩」使用独立包名 `org.body.body_mobile.preview`。它与已有 App 分开安装，权限、密钥和草稿各自保存。点「这台手机 → LCD147 试玩」离线体验本机编译，退出后可单独卸载试玩包。试玩节点不写入设备。其他节点仍支持真机操作，体验时无需插线。

构建使用 Flutter 3.50.2、JDK 21、Android SDK（平台 35 和 36）、NDK 28.2.13676358、CMake 3.22.1、Python 3.9+（含 lzma）和 curl。首次构建需要联网下载依赖。

Flutter 可能把生成文件的绝对路径写入 `libapp.so`。准备把 APK 交给别人之前，先从干净的临时目录构建，避免带出个人主目录。以下命令从 `clients/mobile/` 复制当前提交，不含未提交的改动。使用源码压缩包时直接解压到不含个人信息的临时目录即可。

```sh
preview_root=$(mktemp -d /tmp/spinal-android.XXXXXXXX)
git -C ../.. archive HEAD | tar -x -C "$preview_root"
cd "$preview_root/clients/mobile"
export PUB_CACHE="$preview_root/pub-cache"
python3 tool/bundle_canvas.py
flutter pub get
ORG_GRADLE_PROJECT_bodyPreview=true flutter build apk --release --target-platform android-arm64 --no-pub
python3 ../../spinal-cord/check_deployment_privacy.py "$SPINAL_PROFILE_DIR/hippocampus" --apk build/app/outputs/flutter-apk/app-release.apk && cp build/app/outputs/flutter-apk/app-release.apk "$preview_root/Spinal-Preview.apk"
```

以上检查需将 `SPINAL_PROFILE_DIR` 指向自己的用户数据目录。没有部署数据的 CI 可用 `--generic` 代替海马体路径。检查会展开 APK，扫描编译出的代码和内嵌文件。

本地只开 `bodyPreview=true` 时使用调试签名，不含发布签名、中继配置或更新地址。与公开预览包同名、签名不同，不能相互覆盖。需要保留已有草稿时，请使用另一台测试设备。

[公开预览发布](../../../CONTRIBUTING.md#publishing-the-preview-clients)同时启用 `spinalUnsignedPreview`，由 CI 注入本站的 HTTPS 更新清单。发布机核对来源后用专用密钥签名。用户在「这台手机 → 应用更新」手动检查版本，下载同源 APK，由系统确认安装。试点 App 使用独立包名与签名，按下方步骤准备。

## EE05 本地签发与回归

安卓 0.3.3（53）和 EE05 0.5.36 已在试点渠道发布。操作见[手机接入](../../../docs/guide/mobile.md)。以下命令从仓库根目录执行，目标是源码基座 0.5.36-rc1。将 `--firmware` 改成从设备读回的精确版本，替换 ELF 路径和发行号。发行号须高于当前槽位记录。每个主人复用独立的本地目录，私钥只留在签发端。只把输出的分享包交给手机。

```bash
python3 spinal-cord/runtime/app_publish.py publish --personal "$HOME/.config/body/my-apps" \
  --kind ee05 --app calendar --firmware 0.5.36-rc1 --elf ./calendar.elf \
  --name 我的月历 --description 自用月历 --id my-calendar --release 2026121301 \
  --out ./my-calendar.spinalapp
```

完成 Android debug 或 release Kotlin 编译后，在仓库根目录运行 `bash tests/ee05_owner/check.sh`。它使用临时密钥和模拟 ELF，板端用内存 NVS 和 OpenSSL 替代 ESP-IDF 接口，安卓用模拟 USB 执行已编译会话。依赖 JDK、Gradle 缓存的 Kotlin、org.json（也可设置 `BODY_JSON_JAR`）、OpenSSL 开发包，可通过 OPENSSL_PREFIX 指定目录。另运行 `python3 tests/test_ee05_owner.py` 验证按键及清除恢复。

## Android 正式发布签名

为发布构建设置 `BODY_ANDROID_KEYSTORE`（建议使用绝对路径）、`BODY_ANDROID_STORE_PASSWORD`、`BODY_ANDROID_KEY_ALIAS` 和 `BODY_ANDROID_KEY_PASSWORD`，并设置 `ORG_GRADLE_PROJECT_bodyRequireReleaseSigning=true`。这些值由私有发布环境注入。开发构建可沿用调试签名。

发布前用 Android SDK 的 `apksigner verify --print-certs` 对照当前已分发 APK 的签名证书，核对应用 ID 和递增版本号。覆盖升级须维持签名信任链。应用内更新状态见[交付计划](../../../docs/reference/delivery-plan.md)。

在构建环境中用 `ORG_GRADLE_PROJECT_bodyAppUpdateManifest` 指定预配置的 HTTPS 清单地址。生成清单时使用 `tool/app_update_manifest.py --build-tools <Android SDK build-tools 目录> --baseline <当前已分发 APK> --apk <新 APK> --url <新 APK 的 HTTPS 地址>`。清单和制品放在相同 HTTPS 源，先发布制品，再更新清单。App 当前要求 APK 签名证书与已安装包一致。未配置渠道的构建仍能使用现有器官功能。首次从应用内安装时，Android 可能要求允许 Body 安装应用。

0.2.2 起支持从上一版 APK 做差分。发布时用 `uv run --no-project --with bsdiff4 python tool/app_update_manifest.py ... --delta-dir <输出目录>` 生成补丁和清单。原 APK 摘要须匹配；手机合成后校验完整 APK 的摘要、版本和签名，差分不可用时走完整包下载。补丁至少节省 20% 才发布。试点把 0.2.2 全量作为接入版本，带 `X-Body-APK-Delta: 1` 的客户端从同一地址读取 `android-delta.json`，即可升级到 0.2.3。


构建前通过 `BODY_ANDROID_RELAY_CONFIG` 指定海马体私有目录内的 `android.properties`，格式见[海马体](../../../spinal-cord/HIPPOCAMPUS.md)。更新清单路径为 `/v1/android/update/android.json`。仅配置的主机与端口可使用指定证书指纹，其他 HTTPS 来源使用 Android 系统信任。部署时可通过 `BODY_ANDROID_RELEASE_DIR` 启用中继的只读安卓制品路由；该目录仅包含公开清单和对应 APK。试点 APK 沿用已安装测试版的签名，正式发行证书待确定。


从 0.2.0 起，首页「连接 EE05」带用户按找设备、连接 Wi-Fi、确认刷屏的顺序操作。蓝牙和设备热点都在同一配网页。「神经链路」查看现有器官；「设置」提供应用更新、USB 维护和 LCD147 图传。
