// Optional integration plan. A track is a suggested trial order, not a ROS package dependency.
// All checks describe future Spinal work. A reference describes the upstream interface only.
export const tracks = {
  bridge: ['适配入口', 'Bridge'],
  sense: ['感知', 'Sensing'],
  run: ['运行', 'Runtime'],
  act: ['执行', 'Actuation'],
}

const design = (name) => 'https://design.ros2.org/articles/' + name + '.html'
const repo = (name) => 'https://github.com/' + name
const nav = 'https://docs.nav2.org/rolling/'
const move = 'https://moveit.picknik.ai/main/index.html'
const control = 'https://control.ros.org/jazzy/'
const test = (id, name, zh, en, url) => ({
  id,
  name: typeof name === 'string' ? [name, name] : name,
  check: [zh, en],
  url,
})

export const rosMilestones = [
  {
    id: 'ros2',
    track: 'bridge',
    from: ['special'],
    name: ['ROS 2 机器人', 'ROS 2 robot'],
    caption: 'ROS 2',
    icon: 'M12 3v4M10 3h4M5 7h14l2 3v8l-2 2H5l-2-2v-8zM8 11v3m8-3v3m-6 3h4',
    evidence: [
      '计划把每台运行 ROS 2 的机器人登记为独立器官，由适配器提供获准的感知、导航和操作能力。手机和普通器官无需安装 ROS 2。',
      'Register each robot as an organ. An optional adapter would expose authorised sensing, navigation and manipulation. Phones and other organs need no ROS 2 installation.',
    ],
    tests: [
      test(
        'graph',
        ['节点发现', 'Graph'],
        '只映射获准的节点、名称和类型。关闭适配器后，原 MCP 调用仍可用。',
        'Map only approved nodes, names and types. Existing MCP calls still work with the bridge off.',
        design('ros_on_dds'),
      ),
      test(
        'rmw',
        'RMW / DDS',
        '在隔离的测试域验证发现和重连。相同名称的设备不能跨机体串用。',
        'Exercise discovery and reconnection in a test domain. Keep same-name devices isolated across profiles.',
        repo('ros2/rmw'),
      ),
      test(
        'micro',
        'micro-ROS',
        '可选板端试验。比较内存、待机电流和重连时间，保留原串口协议。',
        'Optional MCU trial. Compare memory, idle current and reconnect time while preserving the serial protocol.',
        repo('micro-ROS/micro_ros_setup'),
      ),
    ],
  },
  {
    id: 'ros2-topic',
    track: 'sense',
    from: ['ros2'],
    name: ['Topic 话题', 'Topics'],
    caption: 'Image · IMU · QoS',
    icon: 'M1 12h5l3-9 5 18 3-9h6',
    evidence: [
      '先把已有的 JPEG 和 IMU 信号转成 ROS 消息。分别显示脊髓未按时收到的样本数和中间件的 QoS 事件。',
      'Map JPEG and IMU signals to ROS messages. Keep Spinal delivery gaps distinct from middleware QoS events.',
    ],
    tests: [
      test(
        'messages',
        ['消息类型', 'Messages'],
        '核对图像编码、IMU 单位、时间戳和坐标系。没有可靠源时间时明确标记接收时间。',
        'Verify image encoding, IMU units, timestamps and frames. Identify receipt time if capture time is unavailable.',
        repo('ros2/common_interfaces'),
      ),
      test(
        'qos',
        'QoS',
        '识别不兼容的可靠性策略，分别统计交付超时与样本过期。最后一个消费者退出后停止主动采样。',
        'Report incompatible reliability policies. Separate deadline misses from expired samples. Stop active reads after the last listener leaves.',
        design('qos_deadline_liveliness_lifespan'),
      ),
      test(
        'sync',
        ['多源同步', 'Time sync'],
        '图像和惯性数据只在允许的时间差内配对，超时释放缓存，不等待旧帧。',
        'Pair images and IMU readings only within a bounded skew. Release expired buffers.',
        repo('ros2/message_filters'),
      ),
    ],
  },
  {
    id: 'ros2-service',
    track: 'run',
    from: ['ros2'],
    name: ['Service 服务', 'Services'],
    caption: 'Request · Response',
    icon: 'M3 7h17l-4-4M21 17H4l4 4 M20 7l-4 4M4 17l4-4',
    evidence: [
      '将一次性能力调用映射为有类型的请求和响应。先开放只读查询。',
      'Map one-shot capabilities to typed requests and responses. Start with read-only queries.',
    ],
    tests: [
      test(
        'srv',
        ['请求与响应', 'Request / reply'],
        '参数类型不符时拒绝转发。写入超时先查实际结果，避免重复操作。',
        'Reject type mismatches. Check the result of a timed-out write before any retry.',
        design('interface_definition'),
      ),
      test(
        'params',
        ['参数管理', 'Parameters'],
        '先读取当前值与约束。只有获准的参数可写，写入后回读核对。',
        'Read current values and constraints. Allow only approved changes and verify them by reading back.',
        design('ros_parameters'),
      ),
    ],
  },
  {
    id: 'ros2-action',
    track: 'act',
    from: ['ros2'],
    name: ['Action 动作', 'Actions'],
    caption: 'Goal · Feedback',
    icon: 'M9 7l8 5-8 5z M12 2a10 10 0 1 1-7.1 2.9 M2 3h4v4',
    evidence: [
      '脊髓已有任务查询。计划绑定 ROS 目标 ID，补充进度反馈、取消和最终结果。',
      'Spinal can query jobs. Bind each job to a ROS goal and add feedback, cancellation and final results.',
    ],
    tests: [
      test(
        'goal',
        ['任务与反馈', 'Goal / feedback'],
        '同一任务只下发一次，进度和结果都能追溯到同一目标。',
        'Submit each job once and correlate progress and results to the same goal.',
        design('actions'),
      ),
      test(
        'cancel',
        ['取消与恢复', 'Cancellation'],
        '取消请求发出后继续核对终态。连接中断后先查原目标，不重复提交。',
        'Confirm the terminal state after cancellation. Reconnect to the original goal without resubmitting it.',
        design('actions'),
      ),
    ],
  },
  {
    id: 'ros2-frames',
    track: 'sense',
    from: ['ros2-topic'],
    name: ['时空与模型', 'Frames & models'],
    caption: 'tf2 · URDF',
    icon: 'M12 3v11l9 5M12 14l-9 5M9 6l3-3 3 3M17 20l4-1-1-4M4 15l-1 4 4 1',
    evidence: [
      '让相机、IMU 和机器人基座使用明确的坐标系及时间基准。',
      'Give cameras, IMUs and the robot base explicit frames and a shared time reference.',
    ],
    tests: [
      test(
        'tf',
        'tf2',
        '按采集时刻将观测转换到目标坐标系，变换缺失或过期时停止使用该观测。',
        'Transform observations at their acquisition time. Reject missing or stale transforms.',
        repo('ros2/geometry2'),
      ),
      test(
        'clock',
        ['仿真时钟', 'ROS time'],
        '暂停、快进或回退仿真时钟后，旧观测不能触发新动作。授权超时仍按真实经过时间计算。',
        'Pause, advance or rewind simulated time without triggering actions from old data. Keep authorization on real elapsed time.',
        design('clock_and_time'),
      ),
      test(
        'urdf',
        'URDF',
        '用机器人模型和关节状态生成坐标树。对照已知姿态核对相机方向和关节轴。',
        'Build the transform tree from the model and joint states. Verify camera orientation and joint axes against a known pose.',
        repo('ros/robot_state_publisher'),
      ),
    ],
  },
  {
    id: 'ros2-runtime',
    track: 'run',
    from: ['ros2-service'],
    name: ['节点与权限', 'Node lifecycle'],
    caption: 'Launch · SROS 2',
    icon: 'M9 3h6v6H9z M2 15h6v6H2z M16 15h6v6h-6z M12 9v3M5 15v-3h14v3',
    evidence: [
      '在神经节主机按需启动组件。将节点状态、设备授权和运行负载分别记录。',
      'Start components on the gateway as needed. Track node state, device permission and resource use separately.',
    ],
    tests: [
      test(
        'lifecycle',
        ['生命周期', 'Lifecycle'],
        '验证配置、激活、停用和清理。停用后释放订阅，不能再调用执行器。',
        'Test configuration, activation, deactivation and cleanup. Drop subscriptions and block actuation while inactive.',
        design('node_lifecycle'),
      ),
      test(
        'launch',
        'Launch',
        '按依赖启动组件。单个组件失败时保留本地 MCP 和诊断入口。',
        'Launch components in order. Keep local MCP and diagnostics available after a component failure.',
        design('roslaunch'),
      ),
      test(
        'sros',
        'SROS 2',
        '限定可访问的话题与服务。撤销脊髓授权后，适配器拒绝新调用。',
        'Restrict topics and services. Reject new bridge calls after Spinal permission is revoked.',
        repo('ros2/sros2'),
      ),
      test(
        'diagnostics',
        ['诊断与负载', 'Diagnostics'],
        '区分无数据、节点故障和链路断开。核对空闲时的 CPU、唤醒次数和设备电流。',
        'Distinguish silence, failed nodes and lost links. Check idle CPU, wakeups and device current.',
        repo('ros/diagnostics'),
      ),
    ],
  },
  {
    id: 'ros2-control',
    track: 'act',
    from: ['ros2-action'],
    name: ['ros2_control', 'ros2_control'],
    caption: 'Hardware · Control',
    icon: 'M3 6h5m4 0h9M3 12h11m4 0h3M3 18h3m4 0h11 M8 4h4v4H8z M14 10h4v4h-4zM6 16h4v4H6z',
    evidence: [
      'Agent 只提交任务目标。硬件读写与高频控制留在本地控制器，先用模拟硬件验证。',
      'The agent submits goals. Local controllers handle high-rate loops and hardware I/O. Start with mock hardware.',
    ],
    tests: [
      test(
        'hardware',
        ['硬件接口', 'Hardware'],
        '核对命令和反馈的单位、范围、刷新周期。断开控制端时进入预定的停止状态。',
        'Verify command and feedback units, limits and update periods. Test the configured stop behavior on disconnect.',
        control + 'index.html',
      ),
      test(
        'manager',
        ['控制器管理', 'Controllers'],
        '两个控制器争用同一命令接口时拒绝冲突，切换后核对实际控制权。',
        'Reject conflicting claims to a command interface and confirm control ownership after switching.',
        control + 'doc/ros2_control/controller_manager/doc/userdoc.html',
      ),
    ],
  },
  {
    id: 'ros2-slam',
    track: 'sense',
    from: ['ros2-frames'],
    name: ['建图与定位', 'Mapping & pose'],
    caption: 'SLAM · Localization',
    icon: 'M2 5l6-3 8 3 6-3v17l-6 3-8-3-6 3z M8 2v17 M16 5v17',
    evidence: [
      '先在模拟场景接入扫描和里程计，再验证地图、机器人位姿与传感器坐标的一致性。',
      'Use simulated scans and odometry first. Verify alignment of the map, robot pose and sensors.',
    ],
    tests: [
      test(
        'mapping',
        'SLAM Toolbox',
        '记录一圈模拟路线，保存地图并在同一场景重新载入，核对闭环位置。',
        'Map a simulated loop, save the map, reload it in the same scene and check closure.',
        repo('SteveMacenski/slam_toolbox'),
      ),
      test(
        'localization',
        ['定位恢复', 'Relocalization'],
        '定位丢失时暂停导航。重定位后核对地图、里程计和基座变换再继续。',
        'Pause on lost localization. Recheck map, odometry and base transforms before resuming.',
        nav,
      ),
    ],
  },
  {
    id: 'ros2-sim',
    track: 'run',
    from: ['ros2-frames', 'ros2-runtime', 'ros2-control'],
    name: ['仿真与回放', 'Simulation'],
    caption: 'Gazebo · RViz · rosbag2',
    icon: 'M3 4h18v13H3z M8 21h8 M12 17v4 M10 8l5 3-5 3z',
    evidence: [
      '把仿真、录制回放和真实器官分开。海马体保留的样本仍按原策略管理。',
      'Separate simulation, recorded playback and real devices. Keep the existing sample retention policy.',
    ],
    tests: [
      test(
        'gazebo',
        'Gazebo',
        '在虚拟机器人上走完感知、发出任务、回读状态。模拟回执始终带来源标记。',
        'Exercise sensing, goal dispatch and feedback on a virtual robot. Mark every simulated result.',
        'https://gazebosim.org/docs/latest/ros2_integration/',
      ),
      test(
        'rviz',
        'RViz 2',
        '在同一视图叠加机器人模型、传感器和路径，与已知场景对齐。',
        'Overlay the robot model, sensors and paths and compare them with the reference scene.',
        repo('ros2/rviz'),
      ),
      test(
        'bag',
        'rosbag2',
        '只录制选定话题并限制占用。在隔离环境重放，确认真实设备没有收到命令。',
        'Record approved topics within a storage budget. Replay in isolation with zero commands to real devices.',
        repo('ros2/rosbag2'),
      ),
    ],
  },
  {
    id: 'ros2-trajectory',
    track: 'act',
    from: ['ros2-control'],
    name: ['轨迹执行', 'Trajectories'],
    caption: 'JointTrajectory',
    icon: 'M4 20a2 2 0 1 0 0-4 2 2 0 1 0 0 4 M20 8a2 2 0 1 0 0-4 2 2 0 1 0 0 4M4 16C4 2 20 22 20 8',
    evidence: [
      '先用模拟关节核对轨迹、控制周期和反馈，保留本地停止与人工接管。',
      'Check trajectories, control periods and feedback on simulated joints. Keep local stop and manual takeover available.',
    ],
    tests: [
      test(
        'trajectory',
        ['跟踪误差', 'Tracking'],
        '核对目标与实测关节曲线。模拟超差时任务应报告失败并停止后续步骤。',
        'Compare target and measured joint traces. Simulated tolerance violations must fail the goal and block further steps.',
        control + 'doc/ros2_controllers/joint_trajectory_controller/doc/userdoc.html',
      ),
      test(
        'preempt',
        ['中断与接管', 'Preemption'],
        '在模拟轨迹中段取消任务，核对最终状态和停止后的关节反馈，再允许新目标。',
        'Cancel a simulated trajectory midway. Check terminal state and joint feedback before accepting another goal.',
        design('actions'),
      ),
    ],
  },
  {
    id: 'ros2-nav',
    track: 'sense',
    from: ['ros2-slam', 'ros2-sim'],
    name: ['Nav2 导航', 'Nav2 navigation'],
    caption: 'Planning · BT',
    icon: 'M3 11 21 3l-8 18-2-8z M11 13 21 3',
    evidence: [
      '由 Agent 选择目的地，导航系统在模拟地图中规划路线、跟踪并反馈进展。',
      'Let the agent choose a destination. Plan and follow the route on a simulated map with progress feedback.',
    ],
    tests: [
      test(
        'nav',
        ['自主导航', 'Navigation'],
        '验证到点、目标不可达和中途取消。对照地图核对最终位姿。',
        'Test arrival, unreachable targets and cancellation. Verify the final pose against the map.',
        nav,
      ),
      test(
        'bt',
        ['行为树', 'Behavior tree'],
        '模拟路径阻塞，检查有限次数的重规划、恢复与退出，避免无限重试。',
        'Block the simulated path and verify bounded replanning, recovery and exit.',
        nav,
      ),
    ],
  },
  {
    id: 'ros2-fleet',
    track: 'run',
    from: ['ros2-sim'],
    name: ['多机协同', 'Multi-robot'],
    caption: 'Namespaces · Fleet',
    icon: 'M9 6a3 3 0 1 0 6 0 3 3 0 1 0-6 0M2 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0M16 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0M10 9l-4 6M14 9l4 6M8 18h8',
    evidence: [
      '先用两台虚拟机器人验证独立身份、坐标前缀和任务归属。再按机体组合技能。',
      'Start with two simulated robots. Verify identity, frame prefixes and job ownership before combining skills.',
    ],
    tests: [
      test(
        'namespaces',
        ['命名空间', 'Namespaces'],
        '两台机器人使用同名器官。切换目标时，消息、变换和权限互不串用。',
        'Give the robots identically named organs. Check isolation of messages, transforms and permissions.',
        design('roslaunch'),
      ),
      test(
        'jobs',
        ['任务分配', 'Dispatch'],
        '让一台模拟机器人离线。另一台保持可用，重连后旧任务不能重复执行。',
        'Disconnect one simulated robot. Keep the other available and prevent replay after reconnection.',
        design('actions'),
      ),
    ],
  },
  {
    id: 'ros2-moveit',
    track: 'act',
    from: ['ros2-sim', 'ros2-trajectory'],
    name: ['MoveIt 2 操作', 'MoveIt 2'],
    caption: 'IK · Planning',
    icon: 'M3 21h12 M6 21l2-7 6-6M4 6a3 3 0 1 0 6 0 3 3 0 1 0-6 0 M7 9l1 5M10 6h6l3 3M16 6l3-3M19 9h3M19 3h3',
    evidence: [
      '让 Agent 描述抓取目标。规划和碰撞检查在仿真环境完成，再核对执行反馈。',
      'Describe a grasp goal through the agent. Plan and collision-check in simulation, then verify feedback.',
    ],
    tests: [
      test(
        'planning',
        ['运动规划', 'Planning'],
        '检查逆运动学、关节限位和场景碰撞。不可达目标不会生成执行请求。',
        'Check inverse kinematics, joint limits and scene collisions. An unreachable target sends no execution request.',
        move,
      ),
      test(
        'grasp',
        ['抓放验证', 'Pick and place'],
        '仿真中完成一次抓放，独立核对物体最终位置，不能只看轨迹执行成功。',
        'Run a simulated pick and place. Verify the final object pose independently of trajectory success.',
        move,
      ),
    ],
  },
]
