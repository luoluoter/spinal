import AVFoundation
import Foundation
import Speech

@main struct AppleTranscriber {
    static func main() async {
        do {
            guard #available(macOS 26, *) else {
                throw CocoaError(.featureUnsupported)
            }
            let arguments = CommandLine.arguments.dropFirst()
            guard arguments.count == 2, let language = arguments.first, let input = arguments.last else {
                throw CocoaError(.fileReadInvalidFileName)
            }
            let locale = Locale(identifier: language)
            guard SpeechTranscriber.isAvailable,
                  await SpeechTranscriber.installedLocales.contains(where: {
                      $0.identifier(.bcp47) == locale.identifier(.bcp47)
                  }) else {
                throw CocoaError(.featureUnsupported)
            }
            if input == "--probe" {
                print(locale.identifier(.bcp47))
                return
            }
            let file = try AVAudioFile(forReading: URL(fileURLWithPath: input))
            let transcriber = SpeechTranscriber(locale: locale, preset: .transcription)
            let analyzer = SpeechAnalyzer(modules: [transcriber])
            async let transcript = transcriber.results.reduce(into: "") {
                $0 += String($1.text.characters)
            }
            do {
                if let end = try await analyzer.analyzeSequence(from: file) {
                    try await analyzer.finalizeAndFinish(through: end)
                } else {
                    await analyzer.cancelAndFinishNow()
                }
            } catch {
                await analyzer.cancelAndFinishNow()
                throw error
            }
            print(try await transcript)
        } catch {
            FileHandle.standardError.write(Data("\(error.localizedDescription)\n".utf8))
            exit(1)
        }
    }
}
