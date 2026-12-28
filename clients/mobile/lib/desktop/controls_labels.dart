import '../phone/mobile_media.dart' show mobileMediaLabels;

/// Capabilities this client understands. An adapter declaration alone does not
/// authorize a new operation or expose arbitrary device configuration tools.
const controlLabels = <String, String>{
  ...mobileMediaLabels,
  'speech.synthesize@1': '合成语音',
  'speech.transcribe@1': '转写声音',
  'vision.describe@1': '解读图片',
  'vision.detect@1': '识别物体',
  'vision.infer@1': '端侧推理',
  'image.generate@1': '生成图片',
  'light.rgb@1': '调节灯色',
  'watcher.status@1': '读取 Watcher 状态',
  'device.settings@1': '读取音量与亮度',
  'power.battery@1': '读取电池电压',
  'display.image@1': '发送图片',
  'display.backlight@1': '调节屏幕亮度',
  'audio.volume@1': '调节音量',
  'wifi.link_status@1': '查看联网状态',
  'clock.rtc@1': '读取时钟',
  'clock.wake_status@1': '读取唤醒记录',
  'storage.sd@1': '查看存储卡',
  'input.events@1': '读取按键与触摸',
};
