export function configuredInstallSource(value) {
  const source = value?.trim()
  if (!source) return undefined
  const error = 'SPINAL_INSTALL_SOURCE must be an HTTP(S) URL without credentials, a query, or a fragment'
  let url
  try {
    url = new URL(source)
  } catch {
    throw new Error(error)
  }
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || /[?#]/.test(source)) {
    throw new Error(error)
  }
  return url.href
}

export function installPrompt(source, english) {
  return english
    ? `Read AGENTS.md in ${source || 'the Spinal folder I provide'}, install and connect Spinal MCP, call first_signal with mood love, show me the result, then help me connect a device.`
    : `请从${source ? `「${source}」` : '我提供的 Spinal 源码文件夹'}读取 AGENTS.md，帮我安装并连接脊髓 MCP。先调用 first_signal 在虚拟屏上比心，给我看结果，再带我接设备。`
}
