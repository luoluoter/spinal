# Changelog

## Spinal 0.1.0 · Give your AI a body.

[Download and update](docs/en/guide/download.md) · [下载和更新](docs/guide/download.md)

- Open `START.html` offline to read a sample note, show a schedule, tilt a pixel pet or change a price tag. Run the same examples through MCP with a verified image and simulated inputs.
- Install the independent Android preview or open the macOS preview with its own offline MCP runtime. Both use client version `0.3.14+64`. Firmware, pilot services and board apps ship separately.
- The release includes a clean source ZIP, both preview clients, a one-minute demo, checksums and the build references. Check [tested combinations and limits](docs/en/reference/delivery-plan.md) before connecting hardware.

无需硬件，双击 `START.html` 试玩四个场景。把源码交给助手，核对本机 MCP 返回的画面。安卓和 Mac 客户端为独立预览，硬件试点与固件版本单列。详见[验收记录](docs/reference/delivery-plan.md)。

## Spinal 0.1.0-rc.1 · Source preview

RC1 is a framework source candidate. Firmware, device apps and client installers have independent versions. The [roadmap](docs/en/reference/roadmap-notes.md) separates public downloads, physical acceptance and proposals such as ROS 2 integration.

本次提供框架源码。可先离线试玩、连接本机 MCP，再编译第一个 EE05 应用。公开安装包、签名固件和真机验收进度见[交付记录](docs/reference/delivery-plan.md)。

### Try it without hardware

- Open [START.html](START.html) locally for a bilingual display demo. Switch to the complex scene to wire simulated sensors, screens and a buzzer together.
- Run `python3 spinal-cord/install.py --check` for a disposable check. For a persistent connection, follow the [assistant setup](README.md#connect-your-assistant) and verify a local MCP image with `first_signal`.
- [Draw a pixel cat for EE05](examples/ee05_ink.md). The example compiles an ELF and verifies a temporary signature against a simulated board. Physical installation and the first visible frame need a real board.

### Runtime and user data

- First startup initializes a private [hippocampus](spinal-cord/HIPPOCAMPUS.md) and records MCP identity. Deployment settings, signing configuration, device records, retained signals and personal app projects live outside the source tree.
- The maps show local storage and notes. The runtime indexes release files and restores encrypted profile archives into a separate directory. Portable JSON exports exclude private projects and notes.
- [Reflex arcs](examples/reflex_demo.py) can run after a session ends. Test [freshness, missed intervals and on-demand sampling](examples/signal_budget.py) or [local gateway execution](examples/ganglion_demo.py) on one host.
- The [release checklist](docs/reference/delivery-plan.md) distinguishes host simulation, component checks and hardware trials. See [Contributing](CONTRIBUTING.md) to run the checks.

### Clients and board compatibility

- Android source `0.3.11+61` adds one-time QR exchange for selected preferences. Review each change before applying it on the computer. The phone keeps an offline copy. Attaching a note to a Pi task is optional. A separate preview build includes an offline LCD147 sandbox.
- The [macOS map](clients/mobile/README.md) uses an existing or bundled local MCP. Pi can draft and preview drawings. EE05 supports local signing and deployment. LCD147 supports source and unsigned ELF export. Local macOS builds use ad hoc signing.
- The [EE05 source baseline](port/xiao_s3_ee05/version.txt) is `0.5.36-rc1`. A package for the `0.5.36` pilot needs a matching firmware target, slot and publisher. Check the [compatibility matrix](docs/reference/compatibility.md) before writing to a device.
- The public EE05 offline linker input is built without deployment keys. USB image checks distinguish the RC, pilot and local builds. Personal app signing still uses the current owner's identity.
- Watcher uses three synthesized barks for voice errors. The [generator](port/sensecap_watcher/make_watcher_bark.py) replaces an audio file with no recorded source.
- LCD147 and Watcher reserve slot 2 for a generic canvas. Older Watcher slot 2 sharing packages require reissue by their original publisher using `canvas`. Installed ELF files keep their ABI.
