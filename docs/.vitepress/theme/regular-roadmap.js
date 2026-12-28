// A lit board records the verified scenario below, not every feature or later release.
const done = (zh, en) => ({ name: [zh, en], done: true })
const todo = (zh, en) => ({ name: [zh, en], done: false })

export const regularMilestones = [
  {
    id: 'ee05',
    from: ['regular'],
    name: ['EE05', 'EE05'],
    icon: 'M3 4h18v14H3z M7 8h10 M7 11h6 M7 14h8 M9 21h6',
    state: 'testing',
    work: [
      done('手机配网', 'Phone setup'),
      done('墨水屏刷新', 'E-paper refresh'),
      todo('分别验证蓝牙和热点', 'BLE and hotspot trials'),
      todo('换网恢复', 'Network recovery'),
    ],
    evidence: [
      '手机配网和墨水屏刷新已有实测记录。蓝牙和设备热点两条路径还需分别复测。',
      'Phone setup and a display refresh worked on hardware. Bluetooth and device hotspot setup still need separate trials.',
    ],
    check: [
      '分别用蓝牙和设备热点配网，确认两次都能刷屏。换网时输错密码，核对原网络仍可用。',
      'Refresh the screen after each setup method. Enter a wrong password for a new network and verify the previous network still works.',
    ],
    link: ['/reference/delivery-plan#异常与恢复', '/reference/roadmap-notes#release'],
    action: ['查看换网验收', 'Hardware checks'],
  },
  {
    id: 'lcd147',
    from: ['regular'],
    name: ['LCD147', 'LCD147'],
    icon: 'M6 2h12v20H6z M9 18h6 M9 11l3-4 3 4 M12 7v7',
    state: 'delivered',
    hardware: true,
    work: [
      done('签名云升级', 'Signed OTA'),
      done('下载中断保留旧槽', 'Interrupted download'),
      done('试启动回滚', 'Trial boot rollback'),
    ],
    evidence: [
      'LCD147 真机已验证签名云升级，以及下载中断和试启动失败后的恢复。',
      'The board passed signed cloud OTA tests, including an interrupted download and a failed trial boot.',
    ],
    check: [
      '正常更新后核对新版本。中断下载时旧槽继续运行，试启动失败后自动回到旧槽。',
      'Confirm the new version after a successful update. The old slot stays active on interruption and boots again after a failed trial.',
    ],
    link: ['/guide/organs', '/reference/roadmap-notes#release'],
    action: ['查看器官清单', 'OTA checks'],
  },
  {
    id: 'watcher',
    from: ['regular'],
    name: ['Watcher', 'Watcher'],
    icon: 'M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18 M8 10v2 M16 10v2 M9 15q3 3 6 0 M20 3l2 3',
    state: 'delivered',
    hardware: true,
    work: [
      done('远程指定版本', 'Remote request'),
      done('固件验签', 'Signature check'),
      done('新槽确认', 'New slot confirmed'),
    ],
    evidence: [
      'SenseCAP Watcher 已实测由脊髓 MCP 主动发起 0.3.25 → 0.3.26 升级，设备验签并确认新槽。',
      'A Spinal MCP request upgraded a SenseCAP Watcher from 0.3.25 to 0.3.26. The device verified the signature and confirmed the new slot.',
    ],
    check: [
      '向选定的 Watcher 下发指定版本，核对重启后同一设备回报的版本和运行槽。',
      'Request a specific version on the selected Watcher. After reboot, verify the version and active slot reported by that device.',
    ],
    link: ['/guide/organs', '/reference/roadmap-notes#release'],
    action: ['查看器官清单', 'OTA checks'],
  },
  {
    id: 'xiao-cam',
    from: ['regular'],
    name: ['XIAO Cam', 'XIAO Cam'],
    icon: 'M2 7h5l2-3h6l2 3h5v13H2z M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M18 10h1',
    state: 'delivered',
    hardware: true,
    work: [
      done('USB 签名升级', 'Signed USB update'),
      done('Wi-Fi 签名升级', 'Signed Wi-Fi update'),
      done('下载中断', 'Interrupted download'),
      done('试启动回滚', 'Trial boot rollback'),
    ],
    evidence: [
      '相机已在真机上分别通过 USB 和 Wi-Fi 升级测试。换网后的长期取图稳定性另行验收。',
      'The camera passed update tests over USB and Wi-Fi. Long-running capture after a network change still needs testing.',
    ],
    check: [
      '对两条升级路径分别核对签名版本。中途断开时保留旧版，试启动失败后恢复旧版。',
      'Verify the signed version over each connection. Preserve the old firmware on interruption and restore it after a failed trial boot.',
    ],
    link: ['/guide/organs', '/contribute/hardware#board-install-paths'],
    action: ['查看器官清单', 'Board update paths'],
  },
  {
    id: 'sticky',
    from: ['regular'],
    name: ['Sticky', 'Sticky'],
    icon: 'M3 3h18v12l-6 6H3z M15 21v-6h6 M7 9l2 2 4-4',
    state: 'testing',
    work: [
      done('模拟认主与解绑', 'Mock pairing and release'),
      done('模拟单次许可', 'Mock one-time grant'),
      todo('真机同主安装', 'Same-owner install'),
      todo('解绑后拒绝旧许可', 'Reject stale consent'),
    ],
    evidence: [
      'reTerminal Sticky 已通过电脑端模拟认主、单次许可和解绑测试。候选固件尚待真机验收。',
      'Host tests simulated pairing, a one-time grant and release on reTerminal Sticky. The candidate firmware still needs a physical trial.',
    ],
    check: [
      '在测试板上认主并安装同主应用。确认异主许可只生效一次，解绑重启后旧许可失效。',
      'Pair a test board and install a same-owner app. Allow a different publisher once. Verify the old grant fails after release and reboot.',
    ],
    link: ['/contribute/advanced#transfer', '/reference/roadmap-notes#release'],
    action: ['查看转交流程', 'Ownership checks'],
  },
  {
    id: 'host-av',
    from: ['regular'],
    name: ['本机音视频', 'Host media'],
    icon: 'M4 4h9v9H4z M13 7l5-3v9l-5-3 M3 18h3l2-3 3 6 3-5 2 2h5',
    state: 'testing',
    work: [
      done('扫描不采集', 'Passive discovery'),
      done('模拟录音与格式校验', 'Mock WAV checks'),
      todo('授权后取图', 'Camera with permission'),
      todo('录音与回放', 'Record and play'),
    ],
    evidence: [
      'macOS 适配器的模拟测试已验证扫描时不采集音视频、录音时长受限、无效音频无法播放。',
      'Mock macOS tests verified passive discovery, recording limits and rejection of invalid audio before playback.',
    ],
    check: [
      '获得系统授权后，分别请求一张新照片和一段短录音。查看照片并回放录音，核对实际画面和声音。',
      'After granting system permissions, request a fresh photo and a short recording. Inspect the photo and listen to the recording.',
    ],
    link: ['/reference/protocol#mcp-interface', '/reference/protocol#capture-example'],
    action: ['查看器官调用', 'Capture example'],
  },
]
