import { regularMilestones } from './regular-roadmap.js'
import { ganglionMilestones } from './ganglion-roadmap.js'
import { piMilestones } from './pi-roadmap.js'
import { rosMilestones } from './ros2-roadmap.js'

// Edges describe the proposed verification order, not runtime dependencies.
export const states = {
  pending: ['待定', 'Pending'],
  research: ['预研', 'Research'],
  development: ['开发', 'Development'],
  testing: ['测试', 'Testing'],
  delivered: ['落地', 'Delivered'],
  retired: ['废弃', 'Retired'],
}

// Only recorded work for the current stage counts. The proposed ROS 2
// scenarios describe future acceptance criteria, not work already underway.
const done = (zh, en) => ({ name: [zh, en], done: true })
const todo = (zh, en) => ({ name: [zh, en], done: false })

export function stageProgress({ state, work }) {
  if (!state || state === 'retired' || state === 'pending' || !work?.length) return null
  return { complete: work.filter((item) => item.done).length, total: work.length }
}

export function overview(nodes) {
  const counts = Object.fromEntries(Object.keys(states).map((state) => [state, 0]))
  // A category organises the map but has no acceptance stage of its own.
  const items = nodes.filter((n) => !n.category)
  for (const node of items) counts[node.state]++
  return { counts, lit: counts.delivered, total: items.length - counts.retired }
}

const spinalMilestones = [
  {
    id: 'spinal',
    state: 'delivered',
    work: [
      done('临时海马体', 'Temporary profile'),
      done('MCP 连接', 'MCP session'),
      done('虚拟屏回执', 'Virtual display'),
      done('虚拟场景', 'Virtual examples'),
    ],
    from: [],
    name: ['脊髓 MCP', 'Spinal MCP'],
    icon: 'M12 2 21 7v10l-9 5-9-5V7z M3 7l9 5 9-5M12 2v20M3 17l9-5 9 5',
    evidence: [
      '独立 Codex 会话通过 MCP 读回相机样张、倾角和画稿。四个虚拟场景均可核对画面。',
      'An isolated Codex session retrieved sample photos, tilt and artwork over MCP. All four virtual examples returned verified images.',
    ],
    check: [
      '在新环境发出比心指令，核对返回的图像。运行虚拟场景前后，真实设备清单应保持一致。',
      'Verify the returned heart image in a clean profile and check that the physical inventory is unchanged after the examples.',
    ],
    link: ['/guide/quickstart#install-and-discover'],
    action: ['查看首次安装', 'First run'],
  },
  {
    id: 'discovery',
    state: 'delivered',
    from: ['core'],
    name: ['器官发现与管理', 'Organ discovery'],
    icon: 'M2 8V3h5M17 3h5v5M2 16v5h5m10 0h5v-5M15 11a4 4 0 1 1-8 0 4 4 0 1 1 8 0Zm-1 3 4 4',
    work: [
      done('区分同型号设备', 'Distinct instances'),
      done('重连保留身份', 'Identity on reconnect'),
      done('核对回执来源', 'Receipt identity'),
    ],
    evidence: [
      '本地测试覆盖了同型号相机的独立登记、USB 重连和错误回执拦截。',
      'Local tests covered two cameras of the same model, USB reconnection and rejected mismatched replies.',
    ],
    check: [
      '重新发现器官时保留原身份和用途。网关在线与器官可用要能分别判断。',
      'Keep each identity and role across scans. Distinguish gateway reachability from organ availability.',
    ],
    link: ['/reference/protocol#organ-contract', '/reference/architecture#layers'],
    action: ['查看器官登记', 'Organ registry'],
  },
  {
    id: 'reflex',
    state: 'delivered',
    work: [
      done('过期拦截', 'Stale samples'),
      done('按需采样', 'On-demand reads'),
      done('本机断线续跑', 'Local recovery'),
    ],
    from: ['core'],
    name: ['信号与反射弧', 'Signals & reflexes'],
    icon: 'M1 12h5l3-9 5 18 3-9h6',
    evidence: [
      '模拟 IMU 由四个订阅共享读取，本地双进程已验证断线续跑。',
      'Four listeners shared a simulated IMU. Two local processes verified disconnected execution.',
    ],
    check: [
      '过期信号不触发动作。按需订阅空闲时，采样线程和设备请求都为零。',
      'Stale signals trigger no action. Idle on-demand subscriptions generate no reads or sampling threads.',
    ],
    link: ['/reference/roadmap-notes#reflex'],
    action: ['查看验证方法', 'See the checks'],
  },
  {
    id: 'apps',
    state: 'delivered',
    work: [
      done('签名校验', 'Signature checks'),
      done('模拟认主', 'Mock pairing'),
      done('授权撤销', 'Revocation'),
    ],
    from: ['core'],
    name: ['信任与授权', 'Trust & grants'],
    icon: 'M12 2 3.5 5.5v6c0 5 4.5 8.5 8.5 10.5 4-2 8.5-5.5 8.5-10.5v-6z M8 12l2.7 2.7L16.5 9',
    evidence: [
      '已用临时密钥和模拟设备验证签名、认主与撤销。',
      'Temporary keys and simulated devices exercised signing, ownership and revocation.',
    ],
    check: [
      '同主应用通过校验，错槽、错误签名和已撤销的许可都被拒绝。',
      'Accept same-owner apps and reject wrong slots, invalid signatures and revoked permits.',
    ],
    link: ['/contribute/elf#distribute-through-the-app-library'],
    action: ['查看签名流程', 'Signing guide'],
  },
  {
    id: 'memory',
    state: 'delivered',
    work: [
      done('本地备份', 'Backup'),
      done('隔离恢复', 'Isolated restore'),
      done('偏好同步', 'Preference sync'),
    ],
    from: ['core'],
    name: ['海马体', 'Hippocampus'],
    icon: 'M4 6a8 3.4 0 1 0 16 0 8 3.4 0 1 0-16 0 M4 6v12a8 3.4 0 0 0 16 0V6 M4 12a8 3.4 0 0 0 16 0',
    evidence: [
      '本地备份、独立恢复和跨端偏好同步已通过隔离测试。',
      'Backup, isolated restore and preference sync passed local checks.',
    ],
    check: [
      '切换机体后身份、设备和应用互相隔离，恢复副本不接管原服务。',
      'Keep identities, devices and apps separate. A restored profile cannot take over the original service.',
    ],
    link: ['/reference/architecture#hippocampus', '/reference/roadmap-notes#memory'],
    action: ['查看数据边界', 'Data boundaries'],
  },
  {
    id: 'ota',
    state: 'testing',
    work: [
      done('差分还原', 'Patch reconstruction'),
      done('模拟回退回报', 'Mock fallback report'),
      todo('逐板断网重连', 'Board reconnection'),
      todo('异常首启回滚', 'Failed first boot'),
    ],
    from: ['apps'],
    name: ['固件升级与回滚', 'OTA & rollback'],
    icon: 'M20 8a9 9 0 1 0 0 9 M20 3v5h-5 M12 16V8 M8.5 11.5 12 8l3.5 3.5',
    evidence: [
      'EE05 已支持差分更新和全量回退，正式候选还需逐板复测。',
      'EE05 supports delta and full-image fallback. Each release candidate still needs board tests.',
    ],
    check: [
      '下载中关热点，旧版仍可用。恢复后自动重连，首启异常能回滚。',
      'Cut Wi-Fi mid-download. Check the old build, automatic reconnection and rollback after a failed first boot.',
    ],
    link: ['/reference/delivery-plan#异常与恢复', '/reference/roadmap-notes#release'],
    action: ['查看断网测试', 'Recovery test'],
  },
  {
    id: 'mobile',
    state: 'testing',
    work: [
      done('应用筛选', 'App filtering'),
      done('模拟 USB 回执', 'Mock USB receipt'),
      todo('真机交替换板', 'Board swaps'),
      todo('实屏核对', 'Physical displays'),
    ],
    from: ['apps', 'memory'],
    name: ['手机跨板部署', 'Phone deployment'],
    icon: 'M8 2h8a2.5 2.5 0 0 1 2.5 2.5v15A2.5 2.5 0 0 1 16 22H8a2.5 2.5 0 0 1-2.5-2.5v-15A2.5 2.5 0 0 1 8 2Z M10 5h4 M11 19h2 M9 12l2 2 4-4',
    evidence: [
      'Pi 已接入手机，应用筛选和 USB 回执已通过模拟测试。',
      'Pi runs on the phone. App filtering and USB receipts passed simulated tests.',
    ],
    check: [
      '同一部手机依次接 LCD147 → EE05 → LCD147。每次只显示适配应用，首屏与安装回执一致。',
      'Connect LCD147 → EE05 → LCD147 to one phone. Only compatible apps should appear. Match the first frame to the install receipt.',
    ],
    link: ['/guide/mobile#two-boards', '/reference/architecture#app-execution'],
    action: ['查看换板步骤', 'Deployment guide'],
  },
  {
    id: 'delivery-paths',
    state: 'testing',
    work: [
      done('安装自检', 'Installer check'),
      done('独立恢复', 'Isolated restore'),
      done('公开源首装', 'Public installation'),
      done('同端口回退', 'Same-port rollback'),
      todo('换机重连', 'Host migration'),
    ],
    from: ['ota', 'mobile'],
    name: ['开箱与迁移', 'Setup & migration'],
    icon: 'M3 9 5 3h14l2 6 M3 9h5l1 3h6l1-3h5v5H3z M12 14v8M8 18l4 4 4-4',
    evidence: [
      '隔离的 Codex 会话已接通 MCP，核对虚拟屏和四个场景。升级失败后旧版可接回原端口。换机重连待验收。',
      'An isolated Codex session verified the display and four scenes over MCP. The old service recovered its port after a failed upgrade. Device migration remains untested.',
    ],
    check: [
      '新用户能从公开源安装并取得首个真实回执。换机恢复后能认回原设备。',
      'Install from a public source, obtain a real receipt and reconnect the original devices after migration.',
    ],
    link: ['/reference/delivery-plan#first-run', '/guide/quickstart#move-to-another-computer'],
    action: ['查看开箱验收', 'First-run checks'],
  },
  {
    id: 'sync',
    state: 'development',
    work: [
      done('双屏模拟', 'Display simulation'),
      done('已确认步骤防重', 'Replay prevention'),
      todo('实屏同价', 'Matching displays'),
      todo('断线续跑', 'Offline recovery'),
    ],
    from: ['mobile'],
    requires: ['gateway'],
    name: ['双屏协作', 'Two displays'],
    icon: 'M11 16H2V5h16v3M7 16v3M4 19h6 M14 10h8v10h-8z',
    evidence: [
      '已模拟两块屏幕的显示流程和任务恢复。还需在 LCD147 和 EE05 上核对画面。',
      'Simulated display and resume checks passed. The LCD147 and EE05 screens still need a physical check.',
    ],
    check: [
      '换一次商品，价签和 LCD 显示同一价格。断线重连后不重刷已确认的屏幕。',
      'Change the product. Both displays show the same price. Do not repeat confirmed writes after reconnection.',
    ],
    link: ['/apps/price-tag-scene#run-price-tag-workflow'],
    action: ['查看双屏流程', 'Two-display workflow'],
  },
  {
    id: 'brain',
    state: 'research',
    work: [
      done('试点场景', 'Pilot scenario'),
      done('授权边界', 'Access scope'),
      todo('原型验证', 'Prototype trial'),
    ],
    from: ['delivery-paths', 'sync'],
    name: ['器官自治 Agent', 'Autonomous agents'],
    icon: 'M12 5C7 0 3 6 5 9C0 10 2 18 6 17C6 22 12 22 12 18V5C17 0 21 6 19 9C24 10 22 18 18 17C18 22 12 22 12 18M5 9Q9 9 8 13M19 9Q15 9 16 13M6 17l2-2M18 17l-2-2',
    evidence: [
      '已选定 EE05 定时刷新作为试点，并划定授权范围。自治原型待验证。',
      'The pilot covers scheduled EE05 refreshes with limited permission. A prototype trial is pending.',
    ],
    check: [
      '先试 EE05 定时刷新。授权到期或被撤销时停止，用户可以随时接管。',
      'Pilot scheduled refresh on EE05. Stop on expiration or revocation and allow manual takeover.',
    ],
    link: ['/reference/roadmap-notes#brain', '/reference/roadmap-notes#reflex'],
    action: ['查看自治规划', 'Autonomy notes'],
  },
]

const categories = [
  {
    id: 'core',
    from: ['spinal'],
    name: ['基础能力', 'Core capabilities'],
    icon: 'M12 2 2 7l10 5 10-5z M2 12l10 5 10-5M2 17l10 5 10-5',
    evidence: [
      '脊髓负责发现器官、传递信号和校验授权。海马体隔离每个机体的数据。',
      'Spinal discovers organs, delivers signals and checks permissions. The hippocampus isolates each body’s data.',
    ],
    link: ['/reference/architecture#layers'],
    action: ['查看架构', 'Architecture'],
  },
  {
    id: 'ganglia',
    from: ['spinal'],
    name: ['神经节', 'Ganglia'],
    icon: 'M12 6v6M5 17l7-5 7 5M9 4a3 3 0 1 0 6 0 3 3 0 0 0-6 0M2 19a3 3 0 1 0 6 0 3 3 0 0 0-6 0M16 19a3 3 0 1 0 6 0 3 3 0 0 0-6 0',
    evidence: [
      '神经节帮脊髓接入远处的器官。按连接环境选择有线主机、双网卡无线主机或公网中继。',
      'A ganglion connects remote organs to Spinal through a wired host, a dual-interface wireless host or a public relay.',
    ],
    link: ['/contribute/advanced', '/reference/architecture#layers'],
    action: ['查看接入方式', 'Connection options'],
  },
  {
    id: 'organs',
    from: ['spinal'],
    name: ['器官', 'Organs'],
    icon: 'M12 3 4 7v10l8 4 8-4V7zM4 7l8 5 8-5M12 12v9M4 12H1m19 0h3M12 3V1',
    evidence: [
      '普通器官提供屏幕、相机等直接能力。特殊器官可以调用其他器官，或把整套机器人系统接入脊髓。',
      'Standard organs expose device functions. Special organs can call other organs or connect a robotic system to Spinal.',
    ],
    link: ['/guide/organs', '/reference/roadmap-notes#organs'],
    action: ['查看器官清单', 'Organ catalog'],
  },
  {
    id: 'regular',
    from: ['organs'],
    name: ['普通器官', 'Standard organs'],
    icon: 'M3 4h18v13H3z M8 21h8M12 17v4M7 9h10M7 12h6',
    evidence: [
      '选择屏幕、相机、Watcher 或本机音视频，查看该项能力的验证范围。',
      'Choose a display, camera, Watcher or host media device to see which functions have been verified.',
    ],
    link: ['/guide/organs', '/reference/roadmap-notes#organs'],
    action: ['查看设备与接口', 'Devices and interfaces'],
  },
  {
    id: 'special',
    from: ['organs'],
    name: ['特殊器官', 'Special organs'],
    icon: 'M12 2l4 2.4v4.8l-4 2.4-4-2.4V4.4z M6 12l4 2.4v4.8l-4 2.4-4-2.4v-4.8z M18 12l4 2.4v4.8l-4 2.4-4-2.4v-4.8z',
    evidence: [
      'Pi 大脑负责调用器官和开发应用。运行 ROS 2 的机器人计划通过适配器登记为器官。',
      'Pi calls organs and builds apps. A proposed adapter would register each robot running ROS 2 as an organ.',
    ],
    link: ['/reference/roadmap-notes#brain', '/reference/roadmap-notes#pi-brain'],
    action: ['了解特殊器官', 'About special organs'],
  },
]

// "parent" determines which branch a toggle controls. "from" draws the
// corresponding paths. Cross-branch prerequisites remain in the inspector.
function inside(parent, items) {
  return items.map((n) => ({ ...n, parent }))
}
function organ([entry, ...children]) {
  return [...inside('special', [entry]), ...inside(entry.id, children)]
}

const [root, ...work] = spinalMilestones
export const milestones = [
  root,
  ...categories.map((n) => ({ ...n, category: true, parent: n.from[0] === root.id ? null : n.from[0] })),
  ...inside('core', work),
  ...inside('ganglia', ganglionMilestones),
  ...inside('regular', regularMilestones),
  ...organ(piMilestones),
  ...organ(rosMilestones.map((item) => ({ state: 'pending', ...item }))),
]

const parents = new Map(milestones.map((n) => [n.id, n.parent]))
export const expandable = new Set(milestones.map((n) => n.parent).filter(Boolean))
export function ancestors(id) {
  const chain = []
  for (let parent = parents.get(id); parent; parent = parents.get(parent)) chain.push(parent)
  return chain
}

export function openBranches(id, saved = null, compact = false) {
  const defaults = categories.map((n) => n.id).filter((key) => !compact || key !== 'core')
  const open = new Set(saved === null ? defaults : saved.split(',').filter((key) => expandable.has(key)))
  if (saved === null && expandable.has(id)) open.add(id)
  for (const key of [id, ...open]) {
    for (const parent of ancestors(key)) open.add(parent)
  }
  return open
}

export function toggleBranch(current, id) {
  const open = new Set(current)
  if (open.has(id)) {
    for (const key of current) {
      if (key === id || ancestors(key).includes(id)) open.delete(key)
    }
  } else {
    for (const key of [id, ...ancestors(id)]) open.add(key)
  }
  return open
}

export function visibleNodes(nodes, open) {
  return nodes.filter((n) => !n.parent || open.has(n.parent))
}
