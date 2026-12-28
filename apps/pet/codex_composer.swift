import AppKit
import ApplicationServices

func attribute(_ element: AXUIElement, _ key: String) -> AnyObject? {
    var value: CFTypeRef?
    return AXUIElementCopyAttributeValue(element, key as CFString, &value) == .success ? value : nil
}

func children(_ element: AXUIElement) -> [AXUIElement] {
    attribute(element, "AXChildren") as? [AXUIElement] ?? []
}

func find(_ element: AXUIElement, depth: Int = 0, where matches: (AXUIElement) -> Bool) -> AXUIElement? {
    if matches(element) { return element }
    guard depth < 50 else { return nil }
    for child in children(element) {
        if let result = find(child, depth: depth + 1, where: matches) { return result }
    }
    return nil
}

func hasLabel(_ element: AXUIElement, role: String, labels: [String]) -> Bool {
    guard attribute(element, "AXRole") as? String == role else { return false }
    return ["AXTitle", "AXDescription"].contains {
        labels.contains(attribute(element, $0) as? String ?? "")
    }
}

guard CommandLine.arguments.count == 2, AXIsProcessTrusted(),
      let app = NSWorkspace.shared.runningApplications.first(where: {
          $0.bundleURL?.path == "/Applications/ChatGPT.app"
      }) else { exit(2) }
let application = AXUIElementCreateApplication(app.processIdentifier)
let title = CommandLine.arguments[1]
let windows = (attribute(application, "AXWindows") as? [AXUIElement] ?? []).filter {
    attribute($0, "AXTitle") as? String == title
}
guard windows.count == 1, let window = windows.first,
      let editor = find(window, where: {
          hasLabel($0, role: "AXTextArea", labels: ["和 Codex 一起工作", "Work with Codex"])
      }),
      let emptyValue = attribute(editor, "AXValue") as? String,
      ["", "和 Codex 一起工作", "Work with Codex"].contains(emptyValue.trimmingCharacters(in: .newlines)),
      let toolbar = attribute(editor, "AXParent") else { exit(2) }
let group = toolbar as! AXUIElement
let busy = find(window, where: { hasLabel($0, role: "AXButton", labels: ["停止", "Stop"]) })
guard busy == nil else { exit(2) }

let data = FileHandle.standardInput.readDataToEndOfFile()
guard let text = String(data: data, encoding: .utf8), !text.isEmpty else { exit(2) }
let value = "AXValue" as CFString
guard AXUIElementSetAttributeValue(editor, value, text as CFString) == .success else { exit(3) }
for _ in 0..<10 {
    let button = find(group, where: {
        hasLabel($0, role: "AXButton", labels: ["发送", "发送消息", "Send", "Send message"])
        && attribute($0, "AXEnabled") as? Bool == true
    })
    if let button, attribute(window, "AXTitle") as? String == title,
       attribute(editor, "AXValue") as? String == text {
        exit(AXUIElementPerformAction(button, kAXPressAction as CFString) == .success ? 0 : 3)
    }
    Thread.sleep(forTimeInterval: 0.1)
}
if attribute(editor, "AXValue") as? String == text {
    AXUIElementSetAttributeValue(editor, value, "" as CFString)
}
exit(3)
