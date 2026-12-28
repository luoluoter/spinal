import CoreGraphics
import Foundation

private let width = 320
private let height = 172
private let buttonTop = 120
private let motionGain: CGFloat = 3

@MainActor
final class Pointer {
    let control: Bool
    let trackpad: Bool
    let portrait: Bool
    private var pressed = false
    private var trackpadButton: CGMouseButton?
    private var previousTouch: CGPoint?
    private var lastButtonActivity: TimeInterval?
    private var buttonWatchdog: Task<Void, Never>?
    private var reportedTouch = false
    private var location = CGPoint.zero

    init(control: Bool, trackpad: Bool = false, portrait: Bool = false) {
        self.control = control
        self.trackpad = trackpad || portrait
        self.portrait = portrait
    }

    func touch(x: Int, y: Int, phase: UInt8) {
        guard (0..<width).contains(x), (0..<height).contains(y) else {
            release()
            return
        }
        if trackpad {
            trackpadTouch(x: portrait ? y : x, y: portrait ? width - 1 - x : y, phase: phase)
            return
        }
        let screen = CGDisplayBounds(CGMainDisplayID())
        location = CGPoint(x: screen.minX + CGFloat(x) / CGFloat(width - 1) * max(0, screen.width - 1),
                           y: screen.minY + CGFloat(y) / CGFloat(height - 1) * max(0, screen.height - 1))
        if control, !reportedTouch, phase == 0 {
            reportedTouch = true
            print("已收到 LCD147 真机触摸")
            fflush(stdout)
        }
        switch phase {
        case 0:
            if pressed { emit(.leftMouseUp) }
            pressed = true
            emit(.mouseMoved)
            emit(.leftMouseDown)
        case 1:
            emit(pressed ? .leftMouseDragged : .mouseMoved)
        case 2:
            release()
        default:
            release()
        }
    }

    private func trackpadTouch(x: Int, y: Int, phase: UInt8) {
        let point = CGPoint(x: x, y: y)
        switch phase {
        case 0:
            if portrait { previousTouch = nil } else { release() }
            if control && !reportedTouch {
                reportedTouch = true
                print("已收到 LCD147 真机触摸")
                fflush(stdout)
            }
            location = CGEvent(source: nil)?.location ?? location
            previousTouch = point
            if !portrait && y >= buttonTop {
                let button: CGMouseButton = x < width / 2 ? .left : .right
                trackpadButton = button
                lastButtonActivity = ProcessInfo.processInfo.systemUptime
                startButtonWatchdog()
                emit(button == .left ? .leftMouseDown : .rightMouseDown, button: button)
            }
        case 1:
            guard let previousTouch else { return }
            self.previousTouch = point
            let nextX = location.x + (point.x - previousTouch.x) * motionGain
            let nextY = location.y + (point.y - previousTouch.y) * motionGain
            if control {
                let screen = CGDisplayBounds(CGMainDisplayID())
                location = CGPoint(x: min(screen.maxX - 1, max(screen.minX, nextX)),
                                   y: min(screen.maxY - 1, max(screen.minY, nextY)))
            } else {
                location = CGPoint(x: nextX, y: nextY)
            }
            if let button = trackpadButton {
                lastButtonActivity = ProcessInfo.processInfo.systemUptime
                emit(button == .left ? .leftMouseDragged : .rightMouseDragged, button: button)
            } else {
                emit(.mouseMoved)
            }
        default:
            if portrait { previousTouch = nil } else { release() }
        }
    }

    func button(id: UInt8, down: UInt8) {
        guard portrait, id == 1 || id == 2, down <= 1 else { return }
        let button: CGMouseButton = id == 2 ? .left : .right
        if down == 1, trackpadButton != button {
            releaseButton()
            location = CGEvent(source: nil)?.location ?? location
            trackpadButton = button
            lastButtonActivity = ProcessInfo.processInfo.systemUptime
            startButtonWatchdog()
            emit(button == .left ? .leftMouseDown : .rightMouseDown, button: button)
        } else if down == 0, trackpadButton == button {
            releaseButton()
        }
    }

    private func startButtonWatchdog() {
        buttonWatchdog = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(200))
                guard !Task.isCancelled, let self, let last = self.lastButtonActivity else { return }
                if ProcessInfo.processInfo.systemUptime - last >= 3 {
                    self.releaseButton()
                    return
                }
            }
        }
    }

    private func releaseButton() {
        lastButtonActivity = nil
        buttonWatchdog?.cancel()
        buttonWatchdog = nil
        if let button = trackpadButton {
            trackpadButton = nil
            emit(button == .left ? .leftMouseUp : .rightMouseUp, button: button)
        }
    }

    func release() {
        previousTouch = nil
        releaseButton()
        guard pressed else { return }
        pressed = false
        emit(.leftMouseUp)
    }

    private func emit(_ type: CGEventType, button: CGMouseButton = .left) {
        if control {
            CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: location,
                    mouseButton: button)?.post(tap: .cghidEventTap)
        } else {
            print(type.rawValue, Int(location.x), Int(location.y))
            fflush(stdout)
        }
    }
}

struct LCDPointer {
    #if !POINTER_APP
    @MainActor
    static func runCLI() async {
        let arguments = Array(CommandLine.arguments.dropFirst())
        guard arguments.count == 2, ["--dry-run", "--dry-run-trackpad", "--dry-run-portrait", "--control", "--control-portrait"].contains(arguments[0]),
              let url = URL(string: arguments[1]), url.scheme == "http",
              ["127.0.0.1", "localhost"].contains(url.host ?? ""),
              url.path.hasPrefix("/v1/lcd-input/"), url.path.hasSuffix("/touch") else {
            fputs("Usage: lcd-pointer --dry-run|--dry-run-trackpad|--dry-run-portrait|--control|--control-portrait http://127.0.0.1:8767/v1/lcd-input/ORGAN/touch\n", stderr)
            exit(2)
        }
        let control = arguments[0].hasPrefix("--control")
        if control, !CGPreflightPostEventAccess(), !CGRequestPostEventAccess() {
            fputs("请先在系统设置的辅助功能中授权，然后重新启动。\n", stderr)
            exit(1)
        }
        let pointer = Pointer(control: control, trackpad: arguments[0] == "--dry-run-trackpad",
                              portrait: arguments[0].hasSuffix("-portrait"))
        let task = Task { try await follow(url, pointer: pointer) }
        signal(SIGINT, SIG_IGN)
        signal(SIGTERM, SIG_IGN)
        let interrupt = DispatchSource.makeSignalSource(signal: SIGINT)
        let terminate = DispatchSource.makeSignalSource(signal: SIGTERM)
        for source in [interrupt, terminate] {
            source.setEventHandler { task.cancel() }
            source.resume()
        }
        defer {
            interrupt.cancel()
            terminate.cancel()
            pointer.release()
        }
        do {
            try await task.value
        } catch {
            if !task.isCancelled {
                pointer.release()
                fputs("LCD147 stream stopped: \(error.localizedDescription)\n", stderr)
                exit(1)
            }
        }
    }

    #endif

    @MainActor
    static func follow(_ url: URL, pointer: Pointer, onStatus: ((String) -> Void)? = nil) async throws {
        while !Task.isCancelled {
            do {
                try await read(url, pointer: pointer, onStatus: onStatus)
                onStatus?("连接已断开，正在重连…")
            } catch let error as URLError where [.timedOut, .networkConnectionLost, .cannotConnectToHost,
                                                  .resourceUnavailable].contains(error.code) {
                onStatus?("等待 LCD147 连接…")
                print("LCD147 连接暂时中断，正在重连")
                fflush(stdout)
            }
            pointer.release()
            try await Task.sleep(for: .milliseconds(750))
        }
    }

    @MainActor
    private static func read(_ url: URL, pointer: Pointer, onStatus: ((String) -> Void)?) async throws {
        var request = URLRequest(url: url, timeoutInterval: 15)
        request.setValue("1", forHTTPHeaderField: "X-Spinal-Command")
        let mode = pointer.portrait ? "portrait-trackpad" : pointer.trackpad ? "trackpad" :
            pointer.control ? "pointer" : nil
        if let mode { request.setValue(mode, forHTTPHeaderField: "X-Body-Touch-Mode") }
        let (bytes, response) = try await URLSession.shared.bytes(for: request)
        guard let http = response as? HTTPURLResponse else { throw URLError(.badServerResponse) }
        if http.statusCode == 409 || http.statusCode == 503 {
            throw URLError(.resourceUnavailable)
        }
        guard http.statusCode == 200, http.value(forHTTPHeaderField: "X-Body-Signal") == "touch" else {
            throw URLError(.badServerResponse)
        }
        guard mode == nil || http.value(forHTTPHeaderField: "X-Body-Touch-Mode") == mode else {
            throw URLError(.badServerResponse)
        }
        try Task.checkCancellation()
        onStatus?("正在用 LCD147 控制鼠标")
        if pointer.control && onStatus == nil {
            print("LCD147 已接管触摸 · Ctrl+C 退出并恢复原触摸")
            fflush(stdout)
        }
        var input = bytes.makeAsyncIterator()
        var previous: UInt32 = 0
        while let first = try await input.next() {
            try Task.checkCancellation()
            var header = [first]
            for _ in 0..<5 {
                guard let byte = try await input.next() else { throw URLError(.cannotDecodeContentData) }
                header.append(byte)
            }
            let sequence = header.prefix(4).reduce(UInt32.zero) { $0 << 8 | UInt32($1) }
            let size = Int(header[4]) << 8 | Int(header[5])
            if size == 0 {
                if sequence != previous { pointer.release() }
                continue
            }
            guard size == 5 || (pointer.portrait && size == 2) else {
                throw URLError(.cannotDecodeContentData)
            }
            var touch: [UInt8] = []
            for _ in 0..<size {
                guard let byte = try await input.next() else { throw URLError(.cannotDecodeContentData) }
                touch.append(byte)
            }
            try Task.checkCancellation()
            if sequence != previous &+ 1 { pointer.release() }
            previous = sequence
            if size == 2 {
                pointer.button(id: touch[0], down: touch[1])
            } else {
                pointer.touch(x: Int(touch[0]) | Int(touch[1]) << 8,
                              y: Int(touch[2]) | Int(touch[3]) << 8, phase: touch[4])
            }
        }
    }
}

#if !POINTER_APP
@main struct PointerCLI {
    @MainActor static func main() async { await LCDPointer.runCLI() }
}
#endif
