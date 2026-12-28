import AVFoundation
import Foundation
import Speech

let wakeWord = "小罗小罗"
// Apple can return 龙 for 罗. Require both name repetitions even for near matches.
private let wakeName = "小[罗羅洛骆駱萝蘿龙龍]"
private let wakePattern = try! NSRegularExpression(pattern: "\(wakeName)[\\p{P}\\s]*\(wakeName)")
private let chatEndpoint = URL(string: "http://127.0.0.1:11434/api/chat")!

@available(macOS 26, *)
@MainActor
final class Speaker {
    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let transcriber = SpeechTranscriber(locale: Locale(identifier: "zh-CN"),
                                               preset: .progressiveTranscription)
    var onStatus: ((String) -> Void)?
    var onTranscript: ((String, Bool) -> Void)?
    private var analyzer: SpeechAnalyzer?
    private var turn: Task<Void, Never>?
    private var armTimeout: Task<Void, Never>?
    private var armed = false
    private var lastWake: (start: CMTime, position: Int)?
    private var generation = UUID()
    private let model: String
    private let voiceProcessing: Bool
    private let testClips: [String]
    private let echoTest: Bool
    private let liveTranscript: Bool
    private var partialShown = false
    private(set) var testedInterruption = false

    init(model: String, voiceProcessing: Bool, testClips: [String], echoTest: Bool, liveTranscript: Bool) {
        self.model = model
        self.voiceProcessing = voiceProcessing
        self.testClips = testClips
        self.echoTest = echoTest
        self.liveTranscript = liveTranscript
    }

    func start() async throws {
        guard SpeechTranscriber.isAvailable,
              await SpeechTranscriber.installedLocales.contains(where: { $0.identifier(.bcp47) == "zh-CN" }),
              let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]) else {
            throw CocoaError(.featureUnsupported)
        }
        try Task.checkCancellation()
        if !testClips.isEmpty {
            engine.attach(player)
            engine.connect(player, to: engine.mainMixerNode, format: nil)
            try engine.start()
            defer { engine.stop(); turn?.cancel() }
            try await testPlayback()
            return
        }
        let input = engine.inputNode
        let output = engine.outputNode
        let speakerFormat = output.outputFormat(forBus: 0)
        do { try input.setVoiceProcessingEnabled(voiceProcessing) }
        catch { throw NSError(domain: "voice processing setup", code: (error as NSError).code) }
        engine.attach(player)
        let mixer = engine.mainMixerNode
        if voiceProcessing {
            // VoiceProcessingIO requires the playback bus to match the current speaker sample rate.
            engine.disconnectNodeOutput(mixer)
            engine.connect(mixer, to: output, format: speakerFormat)
        }
        engine.connect(player, to: mixer, format: nil)
        let hardwareFormat = input.outputFormat(forBus: 0)
        guard hardwareFormat.sampleRate > 0, hardwareFormat.channelCount > 0,
              let monoFormat = AVAudioFormat(standardFormatWithSampleRate: hardwareFormat.sampleRate, channels: 1),
              let converter = AVAudioConverter(from: monoFormat, to: format) else {
            throw CocoaError(.featureUnsupported)
        }
        let (stream, continuation) = AsyncStream<AnalyzerInput>.makeStream(bufferingPolicy: .bufferingNewest(64))
        input.installTap(onBus: 0, bufferSize: 1024, format: hardwareFormat) { buffer, _ in
            let frames = AVAudioFrameCount(ceil(Double(buffer.frameLength) * format.sampleRate / hardwareFormat.sampleRate))
            guard let source = buffer.floatChannelData?[0],
                  let mono = AVAudioPCMBuffer(pcmFormat: monoFormat, frameCapacity: buffer.frameLength),
                  let destination = mono.floatChannelData?[0],
                  let output = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frames) else { return }
            // On this Mac VoiceProcessingIO exposes identical processed audio on multiple channels.
            mono.frameLength = buffer.frameLength
            destination.update(from: source, count: Int(buffer.frameLength))
            var supplied = false
            let status = converter.convert(to: output, error: nil) { _, state in
                state.pointee = supplied ? .noDataNow : .haveData
                defer { supplied = true }
                return supplied ? nil : mono
            }
            if status != .error, output.frameLength > 0 {
                continuation.yield(AnalyzerInput(buffer: output))
            }
        }
        let analyzer = SpeechAnalyzer(modules: [transcriber])
        self.analyzer = analyzer
        defer {
            self.analyzer = nil
            player.stop()
            armTimeout?.cancel()
            input.removeTap(onBus: 0)
            continuation.finish()
            engine.stop()
            turn?.cancel()
        }
        do { try engine.start() }
        catch { throw NSError(domain: "audio engine start", code: (error as NSError).code) }
        try await analyzer.start(inputSequence: stream)
        try Task.checkCancellation()
        print("ready wake=\(wakeWord) model=\(model) echo_cancellation=\(voiceProcessing)")
        fflush(stdout)
        showStatus("🎙 正在监听 · \(wakeWord)")
        if echoTest {
            let results = Task { try await listen() }
            defer { results.cancel() }
            try await Task.sleep(for: .milliseconds(500))
            let id = generation
            try await play(String(repeating: wakeWord + "。", count: 3), generation: id, includeWakeWord: true)
            try await Task.sleep(for: .seconds(3))
            await analyzer.cancelAndFinishNow()
            do { try await results.value } catch is CancellationError { }
            guard generation == id else {
                throw NSError(domain: "echo test detected the speaker wake word", code: 1)
            }
            print("echo_test_passed")
        } else {
            try await listen()
        }
    }

    func stop() async {
        generation = UUID()
        armed = false
        armTimeout?.cancel()
        turn?.cancel()
        player.stop()
        engine.stop()
        await analyzer?.cancelAndFinishNow()
    }

    private func listen() async throws {
        for try await result in transcriber.results {
            try Task.checkCancellation()
            let text = String(result.text.characters)
            onTranscript?(text, result.isFinal)
            showTranscript(text, final: result.isFinal)
            receive(text, range: result.range, final: result.isFinal)
        }
    }

    private func showTranscript(_ text: String, final: Bool) {
        guard liveTranscript else { return }
        let line = text.split(whereSeparator: \.isNewline).joined(separator: " ")
        guard !line.isEmpty else { return }
        clearPartial()
        if final {
            print("确认 · \(line)")
        } else {
            print("识别中 · \(line)", terminator: "")
            partialShown = true
        }
        fflush(stdout)
    }

    private func clearPartial() {
        if partialShown {
            print("\r\u{001B}[2K", terminator: "")
            partialShown = false
        }
    }

    private func showStatus(_ text: String) {
        onStatus?(text)
        guard liveTranscript else { return }
        clearPartial()
        print(text)
        fflush(stdout)
    }

    private func testPlayback() async throws {
        let transcriberPath = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Spinal Cord/apple-transcriber")
        func recognize(_ path: String) throws -> String {
            let process = Process()
            let output = Pipe()
            process.executableURL = transcriberPath
            process.arguments = ["zh-CN", path]
            process.standardOutput = output
            try process.run()
            let text = output.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            guard process.terminationStatus == 0 else { throw CocoaError(.fileReadUnknown) }
            return String(decoding: text, as: UTF8.self)
        }
        let command = try recognize(testClips[0])
        let interruption = try recognize(testClips[1])
        receive(command, range: CMTimeRange(start: .zero, duration: .zero), final: true)
        for _ in 0..<450 where !player.isPlaying {
            try await Task.sleep(for: .milliseconds(100))
        }
        guard player.isPlaying else { throw URLError(.timedOut) }
        try await Task.sleep(for: .milliseconds(600))
        receive(interruption, range: CMTimeRange(start: CMTime(seconds: 10, preferredTimescale: 1000),
                                                 duration: .zero), final: true)
        guard testedInterruption, !player.isPlaying, armed else { throw CocoaError(.featureUnsupported) }
        print("file_input_test_passed")
    }

    func receive(_ text: String, range: CMTimeRange, final: Bool) {
        let nsText = text as NSString
        let match = wakePattern.matches(in: text, range: NSRange(location: 0, length: nsText.length)).last
        if let match, lastWake?.start != range.start || lastWake?.position != match.range.location {
            lastWake = (range.start, match.range.location)
            wake()
        }
        guard final, armed else { return }
        let command = match.map { nsText.substring(from: NSMaxRange($0.range)) } ?? text
        let trimmed = command.trimmingCharacters(in: .whitespacesAndNewlines.union(.punctuationCharacters))
        guard !trimmed.isEmpty else { return }
        armed = false
        armTimeout?.cancel()
        let id = generation
        showStatus("正在生成回复")
        turn = Task {
            do {
                let reply = try await ask(trimmed)
                try Task.checkCancellation()
                self.clearPartial()
                print("reply_ready")
                fflush(stdout)
                try await play(reply, generation: id)
            } catch is CancellationError {
            } catch {
                if !Task.isCancelled {
                    showStatus("回复失败 · \(error.localizedDescription)")
                    FileHandle.standardError.write(Data("turn_error \(error.localizedDescription)\n".utf8))
                }
            }
        }
    }

    private func wake() {
        let wasPlaying = player.isPlaying
        generation = UUID()
        player.stop()
        testedInterruption = wasPlaying && !player.isPlaying
        turn?.cancel()
        armTimeout?.cancel()
        armed = true
        showStatus(wasPlaying ? "已打断 · 正在听下一句" : "已唤醒 · 正在听指令")
        print("wake interrupted_playback=\(wasPlaying) playing=\(player.isPlaying)")
        fflush(stdout)
        armTimeout = Task {
            try? await Task.sleep(for: .seconds(10))
            if !Task.isCancelled {
                armed = false
                showStatus("正在监听 · \(wakeWord)")
            }
        }
    }

    private func ask(_ text: String) async throws -> String {
        struct Message: Codable { let role: String; let content: String }
        struct Request: Encodable {
            let model: String
            let messages: [Message]
            let stream = false
            let think = false
        }
        struct Response: Decodable { let message: Message }
        var request = URLRequest(url: chatEndpoint, timeoutInterval: 45)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(Request(model: model, messages: [
            Message(role: "system", content: "你是本地智能音箱。用简洁、自然的简体中文回答，最多三句话。"),
            Message(role: "user", content: text),
        ]))
        let (data, response) = try await URLSession.shared.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else {
            throw URLError(.badServerResponse)
        }
        let reply = try JSONDecoder().decode(Response.self, from: data).message.content
        guard !reply.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            throw URLError(.cannotDecodeContentData)
        }
        return String(reply.prefix(500))
    }

    private func play(_ text: String, generation id: UUID, includeWakeWord: Bool = false) async throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        defer { try? FileManager.default.removeItem(at: directory) }
        let path = directory.appendingPathComponent("reply.wav")
        let synth = Process()
        synth.executableURL = URL(fileURLWithPath: "/usr/bin/say")
        let textFile = directory.appendingPathComponent("reply.txt")
        let safeText = wakePattern.stringByReplacingMatches(
            in: text, range: NSRange(text.startIndex..., in: text), withTemplate: "唤醒词")
        try Data((includeWakeWord ? text : safeText).utf8).write(to: textFile)
        synth.arguments = ["-v", "Tingting", "--file-format=WAVE", "--data-format=LEI16@48000",
                           "-o", path.path, "-f", textFile.path]
        synth.standardInput = FileHandle.nullDevice
        try await withCheckedThrowingContinuation { (completion: CheckedContinuation<Void, Error>) in
            synth.terminationHandler = { process in
                if process.terminationStatus == 0 { completion.resume() }
                else { completion.resume(throwing: CocoaError(.fileWriteUnknown)) }
            }
            do { try synth.run() } catch { completion.resume(throwing: error) }
        }
        try Task.checkCancellation()
        guard id == generation else { return }
        let audio = try AVAudioFile(forReading: path)
        let format = player.outputFormat(forBus: 0)
        guard let source = AVAudioPCMBuffer(pcmFormat: audio.processingFormat,
                                            frameCapacity: AVAudioFrameCount(audio.length)),
              let converter = AVAudioConverter(from: audio.processingFormat, to: format),
              let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity:
                  AVAudioFrameCount(ceil(Double(audio.length) * format.sampleRate / audio.processingFormat.sampleRate)) + 64) else {
            throw CocoaError(.featureUnsupported)
        }
        try audio.read(into: source)
        var supplied = false
        var conversionError: NSError?
        let status = converter.convert(to: buffer, error: &conversionError) { _, state in
            state.pointee = supplied ? .endOfStream : .haveData
            defer { supplied = true }
            return supplied ? nil : source
        }
        guard status != .error, buffer.frameLength > 0 else {
            throw conversionError ?? CocoaError(.fileReadCorruptFile)
        }
        await withCheckedContinuation { (completion: CheckedContinuation<Void, Never>) in
            player.scheduleBuffer(buffer, completionCallbackType: .dataPlayedBack) { _ in
                completion.resume()
            }
            player.play()
            showStatus("正在播放 · 说「\(wakeWord)」可打断")
            print("playing")
            fflush(stdout)
        }
        if id == generation {
            showStatus("播放结束 · 继续监听")
            print("playback_finished")
            fflush(stdout)
        }
    }
}

#if !MENU_APP
@main struct Main {
    @MainActor
    static func main() async {
        guard #available(macOS 26, *) else {
            FileHandle.standardError.write(Data("macOS 26 required\n".utf8))
            exit(1)
        }
        do {
            var arguments = Array(CommandLine.arguments.dropFirst())
            let liveTranscript = arguments.contains("--live-transcript")
            arguments.removeAll { $0 == "--live-transcript" }
            let voiceProcessing = arguments.first != "--standard-audio"
            if !voiceProcessing { arguments.removeFirst() }
            let echoTest = arguments.first == "--echo-test"
            if echoTest { arguments.removeFirst() }
            let testClips = arguments.first == "--self-test" ? Array(arguments.dropFirst()) : []
            guard arguments.first != "--self-test" || testClips.count == 2 else {
                throw CocoaError(.fileReadInvalidFileName)
            }
            let model = testClips.isEmpty ? arguments.first ?? "qwen3.5:4b-mlx" : "qwen3.5:4b-mlx"
            try await Speaker(model: model, voiceProcessing: voiceProcessing, testClips: testClips,
                              echoTest: echoTest, liveTranscript: liveTranscript).start()
        } catch {
            FileHandle.standardError.write(Data("speaker_error \(error.localizedDescription)\n".utf8))
            exit(1)
        }
    }
}

#endif
