import Cocoa
import FlutterMacOS

class MainFlutterWindow: NSWindow {
  private var mapCommands: FlutterMethodChannel?
  private var piModel: FlutterMethodChannel?

  @IBAction func mapCommand(_ sender: NSMenuItem) {
    guard let key = ["k": "search", "r": "refresh", "0": "reset"][sender.keyEquivalent] else { return }
    mapCommands?.invokeMethod(key, arguments: nil)
  }

  override func awakeFromNib() {
    let controller = FlutterViewController()
    appearance = NSAppearance(named: .darkAqua)
    titleVisibility = .hidden
    titlebarAppearsTransparent = true
    backgroundColor = NSColor(srgbRed: 5 / 255, green: 11 / 255, blue: 25 / 255, alpha: 1)
    controller.backgroundColor = backgroundColor
    contentViewController = controller

    contentMinSize = NSSize(width: 820, height: 580)
    var initial = NSSize(width: 1280, height: 820)
    if let display = screen ?? NSScreen.main {
      let available = contentRect(forFrameRect: display.visibleFrame).size
      initial.width = max(contentMinSize.width, min(initial.width, available.width - 32))
      initial.height = max(contentMinSize.height, min(initial.height, available.height - 32))
    }
    setContentSize(initial)
    center()

    RegisterGeneratedPlugins(registry: controller)
    piModel = PiModel.register(with: controller.engine.binaryMessenger)
    mapCommands = FlutterMethodChannel(
      name: "spinal/map", binaryMessenger: controller.engine.binaryMessenger)
    super.awakeFromNib()
  }
}
