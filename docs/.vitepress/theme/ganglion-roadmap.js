// Keep checks on simulated links separate from deployment and hardware trials.
const done = (zh, en) => ({ name: [zh, en], done: true })
const todo = (zh, en) => ({ name: [zh, en], done: false })

export const ganglionMilestones = [
  {
    id: 'wired',
    from: ['ganglia'],
    name: ['有线神经节', 'Wired gateway'],
    caption: 'LAN + USB',
    icon: 'M4 3h16v11h-4v4H8v-4H4z M8 3v5m4-5v5m4-5v5 M12 18v4',
    state: 'testing',
    work: [
      done('模拟 USB 选路', 'Mock USB route'),
      done('区分主机与屏幕', 'Host vs. screen'),
      todo('网线重连', 'LAN reconnect'),
      todo('实屏核对', 'Physical display'),
    ],
    evidence: [
      '局域网主机通过 USB 连接 LCD147。模拟测试已验证请求发往持有串口的主机，屏幕离线时能单独报告。',
      'A wired host connects to LCD147 over USB. Simulations routed requests to the serial port owner and distinguished an offline screen from a reachable host.',
    ],
    check: [
      '断开再接回测试主机的网线，确认路由仍指向原屏幕。发送新画面，核对回执和实屏。',
      'Reconnect the test host’s Ethernet cable. Verify the route to the same display, send a new image and compare the receipt with the screen.',
    ],
    link: ['/reference/delivery-plan#framework', '/reference/architecture#layers'],
    action: ['查看路由验收', 'Routing checks'],
  },
  {
    id: 'wireless',
    from: ['ganglia'],
    name: ['无线神经节', 'Wi-Fi gateway'],
    caption: 'LAN + WLAN',
    icon: 'M2 8a15 15 0 0 1 20 0 M5 12a10.5 10.5 0 0 1 14 0 M8 16a6 6 0 0 1 8 0 M11 20a1 1 0 1 0 2 0 1 1 0 1 0-2 0',
    state: 'testing',
    work: [
      done('探测身份校验', 'Probe identity'),
      done('模拟器官掉线', 'Mock link loss'),
      todo('双网卡转发', 'Dual-NIC relay'),
      todo('重连后取图', 'Fresh capture'),
    ],
    evidence: [
      '双网卡主机用网线接入局域网，用 Wi-Fi 连接器官。模拟测试已核对神经节身份，并验证器官掉线时仍能显示主机在线。',
      'The host uses Ethernet for the LAN and Wi-Fi for organs. Simulations verified the gateway identity and kept it visible when a device went offline.',
    ],
    check: [
      '经双网卡主机取图。只断开测试相机的 Wi-Fi，确认主机仍在线。恢复后再次拍摄，核对新照片。',
      'Capture through the host, then disconnect only the test camera from Wi-Fi. Check that the host stays online and verify a fresh photo after reconnection.',
    ],
    link: ['/contribute/advanced', '/reference/architecture#verify-camera-request'],
    action: ['查看双网卡接入', 'Camera checks'],
  },
  {
    id: 'cloud',
    from: ['ganglia'],
    name: ['云原生神经节', 'Cloud relay'],
    caption: 'HTTPS',
    icon: 'M5 18a4.5 4.5 0 0 1-.3-9 7.3 7.3 0 0 1 14.1 1.3A3.9 3.9 0 0 1 19 18 M9 14l3-3 3 3 M12 11v10',
    state: 'testing',
    work: [
      done('过期命令拦截', 'Expired requests'),
      done('本地撤权复查', 'Local revocation'),
      todo('跨网撤权', 'Remote revocation'),
      todo('本地功能复测', 'Local operation'),
    ],
    evidence: [
      '公网中继可转发 Watcher 查版请求并返回状态。已在本地验证过期命令拦截和操作令牌撤销。静态站只分发签名文件。',
      'An active relay carries Watcher version checks and status reports. Local tests verified command expiry and token revocation. Static sites only serve signed files.',
    ],
    check: [
      '唤醒测试设备，从外网查版。撤销测试令牌后，确认旧令牌无法再操作设备，设备本地功能仍可用。',
      'Wake the test device and check its version from another network. Revoke the test token. Verify that it loses control and local functions still work.',
    ],
    link: ['/contribute/advanced#transfer', '/reference/roadmap-notes#release'],
    action: ['查看撤权流程', 'Release checks'],
  },
  {
    id: 'gateway',
    state: 'testing',
    work: [
      done('本机断线续跑', 'Local recovery'),
      done('重复执行拦截', 'Replay prevention'),
      todo('跨主机断线', 'Host disconnection'),
      todo('实屏回执', 'Display receipts'),
      todo('待机功耗', 'Idle power'),
    ],
    from: ['ganglia'],
    requires: ['reflex'],
    name: ['断线续跑', 'Offline recovery'],
    icon: 'M9 3h6v6H9zM2 15h6v6H2zM16 15h6v6h-6z M12 9v3M5 15v-3h14v3',
    evidence: [
      '短期授权和防重复执行在本机通过，跨主机链路和功耗待测。',
      'Local tests covered short-lived grants and duplicate requests. Cross-host execution and power still need measurement.',
    ],
    check: [
      '断开控制端后任务只执行一次。重连能核对屏幕回执，并记录空闲电流。',
      'Disconnect the controller. The task runs once. Check the display receipt on reconnect and measure idle current.',
    ],
    link: ['/reference/roadmap-notes#reflex'],
    action: ['查看断线验证', 'Offline test'],
  },
]
