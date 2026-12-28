import Foundation

@main struct WatchdogTest {
    @MainActor static func main() async {
        let pointer = Pointer(control: false, portrait: true)
        // Raw x near zero is the bottom of the upright touchpad.
        pointer.touch(x: 4, y: 60, phase: 0)
        pointer.touch(x: 4, y: 70, phase: 1)
        pointer.touch(x: 4, y: 70, phase: 2)
        pointer.button(id: 2, down: 1)
        pointer.touch(x: 170, y: 50, phase: 0)
        pointer.touch(x: 170, y: 60, phase: 1)
        pointer.touch(x: 170, y: 60, phase: 2)
        try? await Task.sleep(for: .milliseconds(3400))
        pointer.button(id: 1, down: 1)
        pointer.button(id: 1, down: 0)
    }
}
