# 下载和更新

<script setup>
import ReleaseDownloads from '../.vitepress/theme/ReleaseDownloads.vue'
</script>

**给你的 AI 一副身体。** 没有硬件时可以直接[试玩四个场景](./scenes)。本版发布框架和两个客户端预览，真机试点与[固件版本](../reference/compatibility)单独记录。

<ReleaseDownloads />

在 GitHub 阅读这份说明时，点仓库的 **Releases → v0.1.0**，在附件中选 APK、DMG 或 `Spinal-source.zip`。

## 安卓手机

在 ARM64 手机上安装 APK，打开「Spinal 试玩」，点 **这台手机 → LCD147 试玩**，改颜色、换表情。无需连接设备、登录模型或配置服务器。试玩包与已有 Body 分开安装，设置也各自独立。

**更新**　点「这台手机 → 应用更新」，有新版本再点「下载并安装」。按系统提示完成安装。公开版只检查自己的更新渠道，未配置私人中继、设备密钥或试点应用目录。[用手机接入器官](./mobile)

## Mac

支持 macOS 12 及以上的 Apple 芯片和 Intel 机型。打开 DMG，把 Spinal 拖入「应用程序」。首次打开后点 **启动本机脊髓 → 向虚拟屏幕发信号**。已有脊髓的用户先核对连接的机体。

应用使用临时签名，未经 Apple 公证，系统可能阻止打开。遇到限制时可直接用[浏览器试玩](./scenes)或[源码安装](./quickstart#install-and-discover)。更新前退出 App，保留旧版和海马体备份。更换 App 不会自动升级外部运行的 MCP。

## 电脑上的 AI 助手

解压源码，把文件夹交给助手，按[一句话安装](./quickstart#install-and-discover)连接 MCP。只想验证环境时，运行 `python3 spinal-cord/install.py --check`。它临时启用隔离服务，结束后自动停服。

**更新与恢复**　先在新目录解压、执行自检，保留旧源码和当前海马体。让助手确认正在运行的服务归属并备份，再在空闲时切换。连接失败时先恢复旧服务，核对身份、端口和器官清单，别重复烧录。[详细验收记录](../reference/delivery-plan)
