import AppKit
import AVFoundation

@available(macOS 26, *)
@MainActor
final class SpeakerMenu: NSObject, NSApplicationDelegate {
    private var statusItem: NSStatusItem!
    private let stateItem = NSMenuItem()
    private let toggleItem = NSMenuItem()
    private let statusLabel = NSTextField(labelWithString: "")
    private let partialLabel = NSTextField(wrappingLabelWithString: "")
    private let transcriptScroll = NSTextView.scrollableTextView()
    private var transcript: NSTextView { transcriptScroll.documentView as! NSTextView }
    private let windowToggle = NSButton(title: "", target: nil, action: nil)
    private var panel: NSWindow?
    private var speaker: Speaker?
    private var session: Task<Void, Never>?
    private var stopping = false
    private var ready = false
    private var lines: [String] = []
    private var currentStatus = "监听已关闭"

    func applicationDidFinishLaunching(_ notification: Notification) {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        let menu = NSMenu()
        menu.addItem(stateItem)
        menu.addItem(.separator())
        toggleItem.target = self
        toggleItem.action = #selector(toggle)
        menu.addItem(toggleItem)
        let show = NSMenuItem(title: "实时转录…", action: #selector(showTranscripts), keyEquivalent: "")
        show.target = self
        menu.addItem(show)
        menu.addItem(.separator())
        let quit = NSMenuItem(title: "退出智能音箱", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        quit.target = NSApp
        menu.addItem(quit)
        statusItem.menu = menu
        refresh()
        showTranscripts()
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let session else { return .terminateNow }
        Task {
            await stopListening(session)
            sender.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }

    @objc private func toggle() {
        guard !stopping else { return }
        if let session {
            stopping = true
            currentStatus = "正在停止监听…"
            refresh()
            Task { await stopListening(session) }
            return
        }

        currentStatus = "正在启动监听…"
        lines.removeAll()
        transcript.string = ""
        partialLabel.stringValue = ""
        session = Task { [self] in
            defer {
                session = nil
                speaker = nil
                ready = false
                partialLabel.stringValue = ""
                if stopping || Task.isCancelled {
                    currentStatus = "监听已关闭"
                }
                stopping = false
                refresh()
            }
            guard await AVCaptureDevice.requestAccess(for: .audio) else {
                currentStatus = "麦克风未授权，请在系统设置中允许"
                return
            }
            guard !Task.isCancelled else { return }
            let engine = Speaker(model: "qwen3.5:4b-mlx", voiceProcessing: true, testClips: [],
                                 echoTest: false, liveTranscript: false)
            speaker = engine
            engine.onStatus = { [weak self] status in
                guard let self, !self.stopping else { return }
                self.ready = true
                self.currentStatus = status
                self.refresh()
            }
            engine.onTranscript = { [weak self] text, final in
                self?.updateTranscript(text, final: final)
            }
            do {
                try await engine.start()
                currentStatus = "监听已关闭"
            } catch is CancellationError {
                currentStatus = "监听已关闭"
            } catch {
                currentStatus = "启动失败 · \(error.localizedDescription)"
            }
        }
        refresh()
    }

    private func stopListening(_ session: Task<Void, Never>) async {
        session.cancel()
        await speaker?.stop()
        await session.value
    }

    private func refresh() {
        stateItem.title = currentStatus
        stateItem.isEnabled = false
        let title = session == nil ? "开启监听" : stopping ? "正在停止…" : "停止监听"
        toggleItem.title = title
        toggleItem.isEnabled = !stopping
        windowToggle.title = title
        windowToggle.isEnabled = !stopping
        statusLabel.stringValue = currentStatus
        if let button = statusItem.button {
            let symbol = ready ? "mic.fill" : "mic.slash"
            button.image = NSImage(systemSymbolName: symbol, accessibilityDescription: currentStatus)
            button.image?.isTemplate = true
            button.toolTip = "Body 智能音箱 · \(currentStatus)"
        }
    }

    private func updateTranscript(_ text: String, final: Bool) {
        guard !stopping, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        if final {
            partialLabel.stringValue = ""
            lines.append(text)
            if lines.count > 100 { lines.removeFirst() }
            transcript.string = lines.joined(separator: "\n\n")
            transcript.scrollToEndOfDocument(nil)
        } else {
            partialLabel.stringValue = "识别中  " + text
        }
    }

    @objc private func showTranscripts() {
        if panel == nil {
            let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 540, height: 390),
                                  styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
            window.title = "Body 智能音箱"
            window.isReleasedWhenClosed = false
            window.contentMinSize = NSSize(width: 380, height: 260)
            window.center()

            statusLabel.font = .systemFont(ofSize: 16, weight: .semibold)
            statusLabel.lineBreakMode = .byTruncatingTail
            windowToggle.target = self
            windowToggle.action = #selector(toggle)
            windowToggle.bezelStyle = .rounded
            windowToggle.setContentHuggingPriority(.required, for: .horizontal)
            let header = NSStackView(views: [statusLabel, windowToggle])
            header.orientation = .horizontal
            header.distribution = .fill

            let hint = NSTextField(labelWithString: "唤醒词「\(wakeWord)」")
            hint.textColor = .secondaryLabelColor
            partialLabel.textColor = .secondaryLabelColor
            partialLabel.maximumNumberOfLines = 2
            transcript.isEditable = false
            transcript.isSelectable = true
            transcript.font = .systemFont(ofSize: 15)
            transcript.textContainerInset = NSSize(width: 8, height: 8)
            transcript.isVerticallyResizable = true
            transcript.autoresizingMask = [.width]
            transcript.textContainer?.widthTracksTextView = true
            transcriptScroll.borderType = .bezelBorder

            let stack = NSStackView(views: [header, hint, transcriptScroll, partialLabel])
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
                stack.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -16),
                header.widthAnchor.constraint(equalTo: stack.widthAnchor),
                transcriptScroll.widthAnchor.constraint(equalTo: stack.widthAnchor),
                partialLabel.widthAnchor.constraint(equalTo: stack.widthAnchor),
            ])
            window.contentView = content
            panel = window
        }
        refresh()
        NSApp.activate(ignoringOtherApps: true)
        panel?.makeKeyAndOrderFront(nil)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showTranscripts()
        return false
    }
}

@main struct MenuMain {
    @MainActor
    static func main() {
        guard #available(macOS 26, *) else { return }
        let app = NSApplication.shared
        let delegate = SpeakerMenu()
        app.setActivationPolicy(.accessory)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
