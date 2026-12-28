import Cocoa
import CryptoKit
import FlutterMacOS
import Security

/// Same channel contract as Android InkModel. Pi Agent Core runs in the
/// bundled WebView. Neither the credential nor the endpoint is passed to JS.
enum PiModel {
  private static let storage = PiKeychain()

  static func register(with messenger: FlutterBinaryMessenger) -> FlutterMethodChannel {
    let channel = FlutterMethodChannel(name: "body/ink_model", binaryMessenger: messenger)
    channel.setMethodCallHandler { call, reply in
      guard let args = call.arguments as? [String: String],
        let provider = args["profile"], PiCredential.providers.contains(provider)
      else {
        reply(FlutterError(code: "provider", message: "请选择模型服务", details: nil))
        return
      }

      Task { @MainActor in
        do {
          switch call.method {
          case "browser":
            guard provider == "codex", let url = PiCredential.authorize(args["url"]),
              NSWorkspace.shared.open(url)
            else { throw PiFailure("无法打开 ChatGPT 授权页") }
            reply(nil)
          case "status":
            reply(try await storage.read(provider)?.label)
          case "save":
            let credential = try PiCredential(provider, args)
            try await storage.save(credential, provider)
            reply(credential.label)
          case "clear":
            try await storage.remove(provider)
            reply(nil)
          case "readSession", "quota", "generate":
            guard let credential = try await storage.read(provider) else {
              throw PiFailure("请先在 Pi 大脑中设置模型")
            }
            if call.method == "readSession" && provider == "codex" {
              reply(credential.token)
              return
            }
            guard provider != "codex", call.method != "readSession" else {
              throw PiFailure("此操作不支持当前模型服务")
            }
            if call.method == "generate", credential.model != args["model"] {
              throw PiFailure("模型已变更，请重新保存配置")
            }
            let quota = call.method == "quota"
            let request = try credential.request(provider, quota: quota, messages: args["messages"])
            let response = try await PiTransport.fetch(request, limit: quota ? 65_536 : 262_144)
            reply(try PiCredential.parse(response, quota: quota))
          default:
            reply(FlutterMethodNotImplemented)
          }
        } catch {
          // Foundation errors can contain the custom request URL. Return a fixed message.
          let text = (error as? PiFailure)?.reason ?? "模型连接或响应异常，请检查网络和模型设置"
          reply(FlutterError(code: "model", message: text, details: nil))
        }
      }
    }
    return channel
  }
}

struct PiFailure: Error {
  let reason: String
  init(_ reason: String) { self.reason = reason }
}

struct PiCredential: Codable {
  static let providers: Set<String> = ["codex", "zai-coding-cn", "zai", "glm", "openai", "custom"]
  let endpoint: URL
  let token: String
  let model: String
  var label: String { "\(endpoint.host ?? "") · \(model)" }

  static func authorize(_ raw: String?) -> URL? {
    guard let raw, let url = URL(string: raw),
      url.scheme == "https", url.host == "auth.openai.com", url.port == nil,
      url.user == nil, url.password == nil, url.fragment == nil,
      url.path == "/oauth/authorize"
    else { return nil }
    return url
  }

  init(_ provider: String, _ args: [String: String]) throws {
    let raw: String
    switch provider {
    case "codex": raw = "https://chatgpt.com"
    case "zai-coding-cn": raw = "https://open.bigmodel.cn/api/coding/paas/v4/chat/completions"
    case "zai": raw = "https://api.z.ai/api/coding/paas/v4/chat/completions"
    case "glm": raw = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
    case "openai": raw = "https://api.openai.com/v1/chat/completions"
    case "custom": raw = args["endpoint"] ?? ""
    default: throw PiFailure("未知模型服务")
    }
    guard let url = URL(string: raw), url.scheme == "https", url.host?.isEmpty == false,
      url.user == nil, url.password == nil, url.fragment == nil, url.query == nil,
      let key = args["token"], (1...65_536).contains(key.utf8.count),
      key.utf8.allSatisfy({ 33...126 ~= $0 }),
      let id = args["model"], (1...128).contains(id.utf8.count),
      id.rangeOfCharacter(from: .whitespacesAndNewlines.union(.controlCharacters)) == nil
    else { throw PiFailure("请检查 HTTPS 地址、模型和密钥") }
    if provider == "zai-coding-cn" || provider == "zai" {
      guard id.range(of: #"^glm-[0-9][a-z0-9.-]{0,40}$"#, options: .regularExpression) != nil else {
        throw PiFailure("请输入套餐支持的 GLM 模型名称")
      }
    }
    endpoint = url
    token = key
    model = id
  }

  func request(_ provider: String, quota: Bool, messages: String?) throws -> URLRequest {
    let coding = provider == "zai-coding-cn" || provider == "zai"
    if quota {
      guard coding, let host = endpoint.host,
        let url = URL(string: "https://\(host)/api/monitor/usage/quota/limit")
      else { throw PiFailure("此服务不提供套餐额度") }
      var req = URLRequest(url: url, timeoutInterval: 10)
      req.setValue(token, forHTTPHeaderField: "Authorization")
      return req
    }
    guard let messages, messages.utf8.count <= 524_288,
      let turns = try JSONSerialization.jsonObject(with: Data(messages.utf8)) as? [[String: String]],
      turns.map({ $0["role"] ?? "" }) == ["system", "user"] ||
      turns.map({ $0["role"] ?? "" }) == ["system", "user", "assistant", "user"],
      turns.allSatisfy({ $0["content"] != nil && $0.count == 2 })
    else { throw PiFailure("Pi 请求格式不正确或内容过长") }
    var body: [String: Any] = ["model": model, "messages": turns, "stream": false]
    if provider == "openai" {
      body["max_completion_tokens"] = 3000
    } else {
      body["max_tokens"] = 3000
    }
    if coding || provider == "glm" { body["thinking"] = ["type": "disabled"] }
    var req = URLRequest(url: endpoint, timeoutInterval: 60)
    req.httpMethod = "POST"
    req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
    req.setValue("application/json", forHTTPHeaderField: "Content-Type")
    req.httpBody = try JSONSerialization.data(withJSONObject: body)
    return req
  }

  static func parse(_ data: Data, quota: Bool) throws -> String {
    let object = try JSONSerialization.jsonObject(with: data) as? [String: Any]
    if quota, object != nil, let text = String(data: data, encoding: .utf8) { return text }
    guard !quota, let choices = object?["choices"] as? [[String: Any]],
      let first = choices.first, (first["finish_reason"] as? String) == "stop",
      let message = first["message"] as? [String: Any], let text = message["content"] as? String,
      (1...16_384).contains(text.utf16.count)
    else { throw PiFailure("模型未返回完整内容，请重试或调整模型") }
    return text
  }
}

private final class PiTransport: NSObject, URLSessionTaskDelegate {
  func urlSession(_ session: URLSession, task: URLSessionTask,
    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
    completionHandler: @escaping (URLRequest?) -> Void
  ) {
    completionHandler(nil)
  }

  static func fetch(_ request: URLRequest, limit: Int) async throws -> Data {
    let config = URLSessionConfiguration.ephemeral
    config.httpCookieStorage = nil
    config.urlCredentialStorage = nil
    config.urlCache = nil
    config.timeoutIntervalForResource = 80
    let session = URLSession(configuration: config, delegate: PiTransport(), delegateQueue: nil)
    defer { session.invalidateAndCancel() }
    let (bytes, response) = try await session.bytes(for: request)
    switch (response as? HTTPURLResponse)?.statusCode {
    case 200: break
    case 401, 403: throw PiFailure("授权失败，请检查套餐地区和密钥")
    case 429: throw PiFailure("额度不足或请求频繁，请稍后重试")
    default: throw PiFailure("请求未完成，请检查模型和接口")
    }
    var data = Data()
    for try await byte in bytes {
      guard data.count < limit else { throw PiFailure("模型响应过大") }
      data.append(byte)
    }
    return data
  }
}

/// Keep credentials in the current user's login keychain. The caller only
/// provides a provider name, never an arbitrary keychain query or service.
private actor PiKeychain {
  private let service: String = {
    let env = ProcessInfo.processInfo.environment
    let directory = env["SPINAL_PROFILE_DIR"] ?? NSHomeDirectory() + "/Library/Application Support/Spinal Cord"
    let hash = SHA256.hash(data: Data(URL(fileURLWithPath: directory).standardized.path.utf8))
    return "org.body.spinal.pi." + Data(hash).base64EncodedString()
  }()
  private let error = PiFailure("无法访问本机钥匙串，请检查授权")

  private func key(_ provider: String) -> [String: Any] {
    [kSecClass as String: kSecClassGenericPassword,
     kSecAttrService as String: service,
     kSecAttrAccount as String: provider]
  }

  func read(_ provider: String) throws -> PiCredential? {
    var query = key(provider)
    query[kSecReturnData as String] = true
    var item: CFTypeRef?
    let status = SecItemCopyMatching(query as CFDictionary, &item)
    if status == errSecItemNotFound { return nil }
    guard status == errSecSuccess, let data = item as? Data else { throw error }
    return try JSONDecoder().decode(PiCredential.self, from: data)
  }

  func save(_ credential: PiCredential, _ provider: String) throws {
    let query = key(provider)
    let fields: [String: Any] = [
      kSecValueData as String: try JSONEncoder().encode(credential),
      kSecAttrLabel as String: "Spinal Pi · " + provider,
    ]
    let item = query.merging(fields) { _, new in new }
    let status = SecItemAdd(item as CFDictionary, nil)
    if status == errSecDuplicateItem {
      guard SecItemUpdate(query as CFDictionary, fields as CFDictionary) == errSecSuccess else {
        throw error
      }
    } else if status != errSecSuccess {
      throw error
    }
  }

  func remove(_ provider: String) throws {
    let status = SecItemDelete(key(provider) as CFDictionary)
    guard status == errSecSuccess || status == errSecItemNotFound else { throw error }
  }
}
