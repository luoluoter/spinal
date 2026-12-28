# Third-party notices · 第三方来源与许可

Spinal 的原创代码采用根目录的 [MIT 许可](LICENSE)。第三方组件保留各自的许可和署名。发布应用、固件或开发包时，请按实际打包内容核对所附许可。

The [root MIT license](LICENSE) covers Spinal’s own contributions. Third-party materials retain their respective terms and attribution. This index covers bundled sources and selected build inputs. Check the resolved dependencies of each release artifact alongside these notices.

## Boards and fonts · 板级代码与字形

| Material | Origin and terms |
| --- | --- |
| reTerminal Sticky board drivers | Seeed Studio, MIT. [Pinned source and build changes](port/reterminal_sticky/vendor/README.md) · [Vendor license](port/reterminal_sticky/vendor/LICENSE) |
| Watcher board support | CodeCraft AI Hardware contributors, Apache-2.0. [Source notes](port/sensecap_watcher/components/watcher_bsp/src/bsp_camera.c) · [License](port/sensecap_watcher/components/watcher_bsp/LICENSE) |
| Watcher SSCMA camera client | Meta Platforms, Inc. and affiliates, modified by CodeCraft AI Hardware contributors. [Source headers](port/sensecap_watcher/components/sscma_client/camera.c) · [Apache-2.0](port/sensecap_watcher/components/sscma_client/LICENSE) |
| Watcher SPD2010 touch | Derived from Espressif’s driver. [Changes](port/sensecap_watcher/components/esp_lcd_touch_spd2010/README.md) · [Apache-2.0](port/sensecap_watcher/components/esp_lcd_touch_spd2010/license.txt) |
| EE05 menu glyphs | [Source Han Sans SC subset](port/xiao_s3_ee05/main/ee05_menu_glyphs.h) · [SIL OFL 1.1](port/xiao_s3_ee05/assets/SourceHanSansSC-OFL.txt) |
| LCD147 system glyphs and Sticky word cards | [Noto Sans CJK SC](apps/sticky-wordcards/assets/OFL.txt) and [Noto Sans](apps/sticky-wordcards/assets/OFL-NotoSans.txt) bitmap subsets, SIL OFL 1.1. [Card generation](apps/sticky-wordcards/README.md) |
| Watcher [subtitle glyphs](port/sensecap_watcher/assets/watcher_glyphs.bin) | The [board notes](port/sensecap_watcher/README.md) identify Noto Sans SC as the source. [Bitmap generator](port/sensecap_watcher/make_watcher_glyphs.py) · [SIL OFL 1.1](port/sensecap_watcher/assets/OFL-watcher-caption.txt) |

## Watcher media · 角色与提示音

- **柯基角色。** 项目使用 ChatGPT 图像生成功能，以纯文字提示生成[四格原图](port/sensecap_watcher/assets/watcher_dog_source.png)，没有上传参考图。已核对生成记录和原始输出。[固件表情帧](port/sensecap_watcher/assets/watcher_dog_frames.bin)由[打包脚本](port/sensecap_watcher/make_watcher_frames.py)从该图转换。原图和四帧中本项目有权许可的部分沿用根目录的 [MIT 许可](LICENSE)。项目不主张 AI 输出具有独占性。
- **Corgi artwork.** The project generated the four poses in ChatGPT from text alone. The checked-in PNG matches the original output byte for byte. The project offers the PNG and its four packed frames under the [MIT license](LICENSE) to the extent it holds rights in them. No exclusivity is claimed for AI output. See [OpenAI’s terms on content](https://openai.com/policies/terms-of-use/#content).
- PNG SHA-256 `b40fa67697b050e55442462339605db5bfd3b1aef87b0189a48f0378223710b9` · [复核步骤 / Verification](port/sensecap_watcher/README.md#watcher-media)
- [三声提示音](port/sensecap_watcher/assets/watcher_bark.pcm)由[仓库脚本](port/sensecap_watcher/make_watcher_bark.py)合成。The three error barks are synthesized locally without external recordings. The [standalone voice build](port/sensecap_watcher/main/CMakeLists.txt) embeds the frames and audio.

## Client builds · 客户端构建

- Android and macOS share a Flutter project. See the [asset list and direct dependencies](clients/mobile/pubspec.yaml) and [resolved package versions](clients/mobile/pubspec.lock).
- The [macOS packager](clients/mobile/tool/macos/bundle_runtime.py) uses `uv` to obtain CPython 3.12.13 for Apple silicon and Intel, plus [pinned Python packages](clients/mobile/tool/macos/service-requirements.txt). Review the interpreter, native libraries and package notices for both architectures when distributing the app.

- The offline Android QR scanner uses [ZXing Android Embedded](https://github.com/journeyapps/zxing-android-embedded) by JourneyApps and [ZXing core](https://github.com/zxing/zxing) by the ZXing authors, both under Apache-2.0.

- [Pi agent bundle](clients/mobile/assets/ink_pi.js) is built from [the local entry point](clients/mobile/tool/pi/entry.js) and the `@earendil-works/pi-agent-core`, `pi-ai` and `pi-schema` packages at 1.10.0. [Dependency lock](clients/mobile/tool/pi/package-lock.json) · [Earendil MIT license](clients/mobile/android/app/src/main/assets/licenses/pi.txt).
- The Android Node runtime uses [ICU 79.1](https://github.com/unicode-org/icu/blob/release-79.1/LICENSE). The [upstream license and notices](clients/mobile/android/app/src/main/assets/licenses/icu.txt) ship in the APK because the pinned Termux package contains an HTTP error in its license file.
- [EE05 offline linker input](clients/mobile/assets/ee05.sdk) contains ESP32-S3 runtime segments. See the [build recipe](clients/mobile/docs/workshop.md), [packager](clients/mobile/tool/ee05_sdk.py), [board dependency lock](port/xiao_s3_ee05/dependencies.lock) [ESP-IDF v5.5.3 license](clients/mobile/android/app/src/main/assets/licenses/esp-idf.txt) and [component notices](clients/mobile/android/app/src/main/assets/licenses/esp-idf-components.txt) for FreeRTOS, lwIP, wpa_supplicant, Mbed TLS, NimBLE and newlib. Review the component licenses from the corresponding ESP-IDF build when distributing the linked firmware.
- Android builds fetch [esp-serial-flasher](clients/mobile/android/app/src/main/cpp/CMakeLists.txt) and assemble [pinned Node, Pi CLI and shared library inputs](clients/mobile/tool/pi/android.lock.json). [The packager](clients/mobile/tool/pi/android.py) adapts shared library names for Android and extracts available package notices. The source tree includes notices for [esp-serial-flasher](clients/mobile/android/app/src/main/assets/licenses/esp-serial-flasher.txt), [LLVM libc++](clients/mobile/android/app/src/main/assets/licenses/libcxx.txt) and [OpenSSL](clients/mobile/android/app/src/main/assets/licenses/openssl.txt). Check the generated notices in the actual APK against its native libraries.
