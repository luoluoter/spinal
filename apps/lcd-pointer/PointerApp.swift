import AppKit
import CoreGraphics

private let localPort = 18843
private let localSpinal = URL(string: "http://127.0.0.1:8767/v1/commands/list_organs")!

private struct OrganRoutes: Decodable {
    struct Route: Decodable {
        var organ_id: String
        var kind: String
        var ssh_target: String
        var spinal_port: Int
    }
    var organ_routes: [Route]
}

private enum RouteError: LocalizedError {
    case noOwner, ambiguousOwner, invalidRoute

    var errorDescription: String? {
        switch self {
        case .noOwner: "脊髓没有发现在线的 LCD147 所有者"
        case .ambiguousOwner: "发现多个 LCD147，请先指定要控制的器官"
        case .invalidRoute: "脊髓返回了无效的器官路由"
        }
    }
}

@MainActor
final class PointerMenu: NSObject, NSApplicationDelegate {
    private let icon = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private let statusItem = NSMenuItem()
    private let toggleItem = NSMenuItem()
    private let label = NSTextField(wrappingLabelWithString: "")
    private let toggleButton = NSButton(title: "", target: nil, action: nil)
    private var panel: NSWindow?
    private var tunnel: Process?
    private var tunnelDirectory: URL?
    private var session: Task<Void, Never>?
    private var pointer: Pointer?
    private var status = "触摸控制已关闭"
    private var active = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        menu.addItem(statusItem)
        menu.addItem(.separator())
        toggleItem.target = self
        toggleItem.action = #selector(toggle)
        menu.addItem(toggleItem)
        let show = NSMenuItem(title: "显示控制面板…", action: #selector(showPanel), keyEquivalent: "")
        show.target = self
        menu.addItem(show)
        menu.addItem(.separator())
        let quit = NSMenuItem(title: "退出 LCD147 触摸鼠标", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        quit.target = NSApp
        menu.addItem(quit)
        icon.menu = menu
        showPanel()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showPanel()
        return false
    }

    func applicationWillTerminate(_ notification: Notification) {
        stop()
    }

    @objc private func toggle() {
        if session != nil {
            stop()
            return
        }
        guard CGPreflightPostEventAccess() || CGRequestPostEventAccess() else {
            status = "请在「隐私与安全性 → 辅助功能」允许 LCD147 触摸鼠标，再点开启控制。"
            refresh()
            return
        }

        status = "正在从脊髓查询 LCD147…"
        session = Task { [weak self] in
            guard let self else { return }
            do {
                let route = try await self.findOwner()
                try Task.checkCancellation()
                try await self.connect(route)
            } catch {
                if !Task.isCancelled {
                    self.stop(message: error.localizedDescription)
                }
            }
        }
        refresh()
    }

    private func findOwner() async throws -> OrganRoutes.Route {
        var request = URLRequest(url: localSpinal, timeoutInterval: 4)
        request.httpMethod = "POST"
        request.httpBody = Data("{}".utf8)
        request.setValue("1", forHTTPHeaderField: "X-Spinal-Command")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let (data, response) = try await URLSession.shared.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else {
            throw URLError(.badServerResponse)
        }
        let routes = try JSONDecoder().decode(OrganRoutes.self, from: data).organ_routes.filter { $0.kind == "lcd147" }
        guard let route = routes.first else { throw RouteError.noOwner }
        guard routes.count == 1 else { throw RouteError.ambiguousOwner }
        guard route.organ_id.range(of: "^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$", options: .regularExpression) != nil,
              route.ssh_target.range(of: "^(?:[A-Za-z0-9_][A-Za-z0-9_.-]*@)?[A-Za-z0-9][A-Za-z0-9.-]{0,100}$",
                                     options: .regularExpression) != nil,
              (1...65535).contains(route.spinal_port) else {
            throw RouteError.invalidRoute
        }
        return route
    }

    private func connect(_ route: OrganRoutes.Route) async throws {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("body-lcd-" + UUID().uuidString.prefix(8))
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        tunnelDirectory = directory
        let socket = directory.appendingPathComponent("ssh").path
        let ssh = URL(fileURLWithPath: "/usr/bin/ssh")
        let connection = Process()
        connection.executableURL = ssh
        connection.arguments = [
            "-NT", "-M", "-S", socket, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=5", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=2",
            "-L", "127.0.0.1:\(localPort):127.0.0.1:\(route.spinal_port)", route.ssh_target,
        ]
        connection.standardInput = FileHandle.nullDevice
        connection.standardOutput = FileHandle.nullDevice
        let errors = Pipe()
        connection.standardError = errors
        connection.terminationHandler = { [weak self] process in
            let data = errors.fileHandleForReading.readDataToEndOfFile()
            let detail = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            Task { @MainActor in
                guard let self, self.tunnel === process else { return }
                self.stop(message: detail.isEmpty ? "器官所有者连接已断开" : "器官所有者连接失败 · \(detail)")
            }
        }
        try connection.run()
        tunnel = connection
        status = "正在连接 LCD147…"
        refresh()
        var tunnelReady = false
        for _ in 0..<30 {
            try Task.checkCancellation()
            let probe = Process()
            probe.executableURL = ssh
            probe.arguments = ["-S", socket, "-O", "check", route.ssh_target]
            probe.standardOutput = FileHandle.nullDevice
            probe.standardError = FileHandle.nullDevice
            try probe.run()
            probe.waitUntilExit()
            if probe.terminationStatus == 0 {
                tunnelReady = true
                break
            }
            try await Task.sleep(for: .milliseconds(200))
        }
        guard tunnelReady, connection.isRunning else {
            throw URLError(.cannotConnectToHost)
        }
        let pointer = Pointer(control: true, portrait: true)
        self.pointer = pointer
        let url = URL(string: "http://127.0.0.1:\(localPort)/v1/lcd-input/\(route.organ_id)/touch")!
        try await LCDPointer.follow(url, pointer: pointer) { [weak self] message in
            guard let self, self.tunnel === connection, !Task.isCancelled else { return }
            self.status = message
            self.active = message == "正在用 LCD147 控制鼠标"
            self.refresh()
        }
    }

    private func stop(message: String = "触摸控制已关闭") {
        let connection = tunnel
        tunnel = nil
        session?.cancel()
        session = nil
        pointer?.release()
        pointer = nil
        if let connection, connection.isRunning { connection.terminate() }
        if let tunnelDirectory { try? FileManager.default.removeItem(at: tunnelDirectory) }
        tunnelDirectory = nil
        status = message
        active = false
        refresh()
    }

    private func refresh() {
        let title = session == nil ? "开启控制" : "停止控制"
        toggleButton.title = title
        toggleItem.title = title
        statusItem.title = status
        label.stringValue = status
        icon.button?.image = NSImage(systemSymbolName: active ? "cursorarrow.rays" : "cursorarrow",
                                    accessibilityDescription: status)
        icon.button?.image?.isTemplate = true
        icon.button?.toolTip = "LCD147 触摸鼠标 · \(status)"
    }

    @objc private func showPanel() {
        if panel == nil {
            let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 390, height: 140),
                                  styleMask: [.titled, .closable], backing: .buffered, defer: false)
            window.title = "LCD147 触摸鼠标"
            window.isReleasedWhenClosed = false
            let target = NSTextField(labelWithString: "LCD147 按键朝上 · 全屏滑动 · 实体左右键")
            target.textColor = .secondaryLabelColor
            label.font = .systemFont(ofSize: 14, weight: .semibold)
            label.maximumNumberOfLines = 2
            toggleButton.bezelStyle = .rounded
            toggleButton.target = self
            toggleButton.action = #selector(toggle)
            let stack = NSStackView(views: [target, label, toggleButton])
            stack.orientation = .vertical
            stack.alignment = .leading
            stack.spacing = 10
            stack.translatesAutoresizingMaskIntoConstraints = false
            let content = NSView()
            content.addSubview(stack)
            NSLayoutConstraint.activate([
                stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 18),
                stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -18),
                stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 16),
                label.widthAnchor.constraint(equalTo: stack.widthAnchor),
            ])
            window.contentView = content
            window.center()
            panel = window
        }
        refresh()
        NSApp.activate(ignoringOtherApps: true)
        panel?.makeKeyAndOrderFront(nil)
    }
}

@main struct PointerApp {
    @MainActor static func main() {
        let app = NSApplication.shared
        let delegate = PointerMenu()
        app.setActivationPolicy(.accessory)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
