# Download and update

<script setup>
import ReleaseDownloads from '../../.vitepress/theme/ReleaseDownloads.vue'
</script>

**Give your AI a body.** [Try four examples](./scenes) without any hardware. This release includes the framework and two preview clients. Hardware trials and [firmware versions](../reference/compatibility) are tracked separately.

<ReleaseDownloads english />

Reading this on GitHub? Open **Releases → v0.1.0** and select the APK, DMG or `Spinal-source.zip` from the assets.

## Android

Install the APK on an arm64 phone. Open **Spinal 试玩 → 这台手机 → LCD147 试玩** to change colors and expressions. The demo needs no hardware, accounts or server. It installs alongside the pilot app and has separate storage.

**Update**　Open **这台手机 → 应用更新** to check manually. Tap **下载并安装** when a new build appears, then follow the Android installer. This preview has its own update channel. It contains no private relay, device keys or pilot catalog. [Connect a board](./mobile)

## macOS

For Apple silicon and Intel Macs running macOS 12 or later. Open the DMG and drag Spinal to Applications. Choose **启动本机脊髓 → 向虚拟屏幕发信号** to start the local service and signal a virtual display. If a service is already running, verify its identity first.

The preview is ad hoc signed and has no Apple notarization. If macOS blocks it, use the [browser demo](./scenes) or [source install](./quickstart#install-and-discover). To update, quit Spinal first and keep the old app and a profile backup. Replacing the app leaves separate MCP services unchanged.

## Your computer’s AI assistant

Extract the source, open the folder with your assistant and use the [one-prompt setup](./quickstart#install-and-discover). For a temporary check, run `python3 spinal-cord/install.py --check`. The isolated service stops automatically.

**Upgrade and recovery**　Unpack a new copy and check it first. Keep the previous sources and profile. Have the assistant confirm service ownership and back up your data before switching during an idle period. If the new service fails, restore the previous one and verify identity, port and device inventory before retrying any writes. [Release checks](../reference/delivery-plan)
