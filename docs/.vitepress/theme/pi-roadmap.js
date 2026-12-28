// The mobile pilot has separate checks for model accounts, device receipts and on-board results.
const done = (zh, en) => ({ name: [zh, en], done: true })
const todo = (zh, en) => ({ name: [zh, en], done: false })

export const piMilestones = [
  {
    id: 'pi',
    from: ['special'],
    name: ['Pi 大脑', 'Pi brain'],
    icon: 'M12 5a4 4 0 0 0-8 1v2a5 5 0 0 0 0 8v1a4 4 0 0 0 8 1V5a4 4 0 0 1 8 1v2a5 5 0 0 1 0 8v1a4 4 0 0 1-8 1 M4 8h2l2 2 M4 16h2l2-2 M20 8h-2l-2 2 M20 16h-2l-2-2',
    state: 'testing',
    work: [
      done('手机内置 Pi', 'Built-in Pi'),
      done('地图调用轨迹', 'Map traces'),
      todo('真机换板', 'Board swaps'),
      todo('旧确认失效', 'Stale approvals'),
    ],
    evidence: [
      '手机内置 Pi，可调用器官、开发和部署应用。地图上的信号往返已用模拟数据验证。',
      'The built-in phone agent can call organs and build and deploy apps. Map traces have been checked with simulated data.',
    ],
    check: [
      '在同一部手机上先后连接 EE05 和 LCD147。换板后，旧确认应失效，回执应来自当前设备。',
      'Switch from EE05 to LCD147 on one phone. The old approval must expire and the next receipt must identify the new board.',
    ],
    link: ['/guide/mobile#pi-brain', '/reference/roadmap-notes#pi-brain'],
    action: ['查看 Pi 指南', 'Pi brain guide'],
  },
  {
    id: 'pi-models',
    from: ['pi'],
    name: ['模型与额度', 'Model quotas'],
    icon: 'M3 18a10 10 0 1 1 18 0 M12 14l5-6 M9.5 14a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0 M6 9l1.5 1 M12 5v2 M6 20h12',
    state: 'testing',
    work: [
      done('模型切换入口', 'Model selector'),
      done('额度周期显示', 'Usage windows'),
      todo('账号登录', 'Live sign-in'),
      todo('额度比对', 'Quota comparison'),
    ],
    evidence: [
      '支持 Codex 登录和 GLM Coding Plan。额度环按服务返回的周期显示剩余比例。',
      'Pi supports Codex sign-in and GLM Coding Plan. The ring shows the remaining share for each usage window the provider reports.',
    ],
    check: [
      '在手机上切换两个账号，逐一核对剩余额度和重置时间。服务未返回额度时应留空。',
      'Switch accounts on the phone. Compare each quota and reset time with the provider. Leave missing values blank.',
    ],
    link: ['/guide/mobile#pi-brain', '/reference/roadmap-notes#pi-brain'],
    action: ['查看登录与额度', 'Model access'],
  },
  {
    id: 'pi-control',
    from: ['pi'],
    name: ['器官调用', 'Organ calls'],
    icon: 'M3 5h16l-4-3 M19 5l-4 4 M21 19H5l4-4 M5 19l4 3 M2 10h5v4H2z M17 10h5v4h-5z M9 12h6',
    state: 'testing',
    work: [
      done('模拟 USB 回执', 'Mock USB receipt'),
      done('模拟 MCP 失败', 'Mock MCP failure'),
      todo('设备启停', 'Start and stop'),
      todo('远程断线', 'Remote disconnect'),
    ],
    evidence: [
      'Pi 能读取本地 USB 槽位，也能通过脊髓 MCP 调用远端器官。已模拟设备回执和调用失败。',
      'Pi reads local USB slots and calls remote organs over Spinal MCP. Tests simulated receipts and failed requests.',
    ],
    check: [
      '让 Pi 启停 EE05 上的应用，核对屏幕与回执。远程调用中途断线时，地图应显示未确认。',
      'Ask Pi to start and stop an EE05 app. Match the screen to the receipt. Interrupt a remote call and check for an unconfirmed result.',
    ],
    link: ['/reference/delivery-plan#current', '/reference/architecture#layers'],
    action: ['查看实测步骤', 'How calls work'],
  },
  {
    id: 'pi-build',
    from: ['pi'],
    name: ['编译与部署', 'Build & deploy'],
    icon: 'M7 4 2 9l5 5 M17 4l5 5-5 5 M12 10v10 M8 16l4 4 4-4 M4 18v4h16v-4',
    state: 'testing',
    work: [
      done('本机编译 ELF', 'Local ELF build'),
      done('模拟器绘图', 'Emulated display'),
      todo('跨板草稿隔离', 'Separate drafts'),
      todo('实屏首帧', 'First frame'),
    ],
    evidence: [
      '手机可将 EE05 黑白画稿和 LCD147 彩色画稿编译为 ELF。LCD147 已通过模拟器绘图验证。',
      'The phone builds ELF apps from monochrome EE05 and color LCD147 drawings. The LCD147 rendering check passed in emulation.',
    ],
    check: [
      '让 Pi 在两块板上分别画一只猫。换板后核对草稿，写入后比对读回版本、首帧和预览。',
      'Ask Pi for a cat on each board. Verify separate drafts, then check the installed version and compare each first frame with its preview.',
    ],
    link: ['/guide/mobile#panel', '/contribute/elf#distribute-through-the-app-library'],
    action: ['查看画稿部署', 'ELF deployment'],
  },
]
