import Cocoa
import Testing
@testable import Spinal

struct RunnerTests {
  @Test @MainActor func mainWindowSupportsMapResizing() throws {
    let window = try #require(NSApp.windows.first { $0.contentViewController != nil })
    #expect(window.styleMask.contains(.resizable))
    #expect(window.contentMinSize == NSSize(width: 820, height: 580))
  }

  @Test func localizedMainMenuIsBundled() {
    #expect(Bundle.main.bundleIdentifier == "org.body.spinal")
    #expect(Bundle.main.localizations.contains("zh-Hans"))
  }
}

struct PiModelTests {
  private let settings = [
    "model": "glm-5.3", "endpoint": "https://custom.invalid/complete", "token": "fixture"
  ]

  @Test func fixedPlanRoutesAndQuota() throws {
    for (provider, host) in [("zai-coding-cn", "open.bigmodel.cn"), ("zai", "api.z.ai")] {
      let credential = try PiCredential(provider, settings)
      let plan = try credential.request(provider, quota: false,
        messages: #"[{"role":"system","content":"plan"},{"role":"user","content":"inventory"}]"#)
      #expect(plan.url?.host == host)
      #expect(plan.url?.path == "/api/coding/paas/v4/chat/completions")
      #expect(plan.value(forHTTPHeaderField: "Authorization") == "Bearer fixture")
      let quota = try credential.request(provider, quota: true, messages: nil)
      #expect(quota.url?.host == host)
      #expect(quota.url?.path == "/api/monitor/usage/quota/limit")
      #expect(quota.value(forHTTPHeaderField: "Authorization") == "fixture")
    }
    let metered = try PiCredential("glm", settings)
    #expect(metered.endpoint.path == "/api/paas/v4/chat/completions")
    #expect(throws: PiFailure.self) {
      try metered.request("glm", quota: true, messages: nil)
    }
  }

  @Test func rejectsUnsafeEndpointsAndIncompletePlans() throws {
    #expect(PiCredential.authorize("https://auth.openai.com/oauth/authorize") != nil)
    #expect(PiCredential.authorize("https://auth.openai.com.invalid/oauth/authorize") == nil)
    for url in ["http://custom.invalid/", "https://custom.invalid/?key=1",
                "https://test@custom.invalid", "https://custom.invalid/chat#fragment"] {
      var custom = settings
      custom["endpoint"] = url
      #expect(throws: PiFailure.self) { try PiCredential("custom", custom) }
    }
    let truncated = Data(#"{"choices":[{"finish_reason":"length","message":{"content":"partial"}}]}"#.utf8)
    #expect(throws: PiFailure.self) { try PiCredential.parse(truncated, quota: false) }
    let complete = Data(#"{"choices":[{"finish_reason":"stop","message":{"content":"ok"}}]}"#.utf8)
    #expect(try PiCredential.parse(complete, quota: false) == "ok")
  }
}
