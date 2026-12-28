import AVFoundation
import Foundation

guard CommandLine.arguments.count == 3,
      let seconds = Double(CommandLine.arguments[1]),
      seconds > 0, seconds <= 5.1 else {
    exit(2)
}

let output = URL(fileURLWithPath: CommandLine.arguments[2])
do {
    let recorder = try AVAudioRecorder(url: output, settings: [
        AVFormatIDKey: Int(kAudioFormatLinearPCM),
        AVSampleRateKey: 16000,
        AVNumberOfChannelsKey: 1,
        AVLinearPCMBitDepthKey: 16,
        AVLinearPCMIsFloatKey: false
    ])
    guard recorder.record(forDuration: seconds) else {
        FileHandle.standardError.write(Data("Could not start microphone recording\n".utf8))
        exit(1)
    }
    RunLoop.current.run(until: Date(timeIntervalSinceNow: seconds + 0.2))
    recorder.stop()
} catch {
    FileHandle.standardError.write(Data("Could not initialize the default microphone\n".utf8))
    exit(1)
}
