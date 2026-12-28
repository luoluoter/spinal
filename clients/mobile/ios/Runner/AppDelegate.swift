import AVFoundation
import Flutter
import UIKit

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  private var torchOff: DispatchWorkItem?

  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
    guard let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "BodyMobileMedia") else { return }
    FlutterMethodChannel(name: "body/mobile_media", binaryMessenger: registrar.messenger())
      .setMethodCallHandler { [weak self] call, result in
        switch call.method {
        case "setTorch":
          guard let arguments = call.arguments as? [String: Any],
                let enabled = arguments["enabled"] as? Bool else {
            result(FlutterError(code: "invalid_input", message: "缺少手电筒开关状态", details: nil))
            return
          }
          self?.setTorch(enabled, result: result)
        case "captureScreen":
          self?.captureScreen(result)
        default:
          result(FlutterMethodNotImplemented)
        }
      }
  }

  private func setTorch(_ enabled: Bool, result: FlutterResult) {
    let mode: AVCaptureDevice.TorchMode = enabled ? .on : .off
    guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back),
          device.hasTorch, device.isTorchAvailable, device.isTorchModeSupported(mode) else {
      result(FlutterError(code: "torch_unavailable", message: "后置手电筒不可用", details: nil))
      return
    }
    do {
      try device.lockForConfiguration()
      device.torchMode = mode
      device.unlockForConfiguration()
      torchOff?.cancel()
      if enabled {
        let task = DispatchWorkItem {
          guard (try? device.lockForConfiguration()) != nil else { return }
          device.torchMode = .off
          device.unlockForConfiguration()
        }
        torchOff = task
        DispatchQueue.main.asyncAfter(deadline: .now() + 15, execute: task)
      } else {
        torchOff = nil
      }
      result(enabled)
    } catch {
      result(FlutterError(code: "torch_unavailable", message: error.localizedDescription, details: nil))
    }
  }

  private func captureScreen(_ result: FlutterResult) {
    let window = UIApplication.shared.connectedScenes
      .compactMap { $0 as? UIWindowScene }
      .filter { $0.activationState == .foregroundActive }
      .flatMap { $0.windows }
      .first { $0.isKeyWindow }
    guard let window = window else {
      result(FlutterError(code: "capture_failed", message: "Body App 不在前台", details: nil))
      return
    }
    let renderer = UIGraphicsImageRenderer(bounds: window.bounds)
    let image = renderer.image { _ in window.drawHierarchy(in: window.bounds, afterScreenUpdates: true) }
    guard let jpeg = image.jpegData(compressionQuality: 0.8), let bitmap = image.cgImage else {
      result(FlutterError(code: "capture_failed", message: "无法截取 Body App 画面", details: nil))
      return
    }
    result(["bytes": FlutterStandardTypedData(bytes: jpeg), "width": bitmap.width, "height": bitmap.height])
  }
}
