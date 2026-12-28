import Foundation

/// Runs the Python helper and talks to it over its two pipes, one JSON object per line.
final class Helper: @unchecked Sendable {
    struct Failure: Error {
        let code: String
    }

    private struct Head: Decodable {
        let id: Int
    }

    private struct Reply<T: Decodable>: Decodable {
        let result: T?
        let error: String?
    }

    static let support = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/StemSplitterZ")
    static let log = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Logs/StemSplitterZ.log")
    /// The Python that runs the helper: the app's own, in a copy from the DMG (packaging/build-dmg.sh),
    /// or the one install.sh set up.
    static let python: URL = {
        if let inside = Bundle.main.resourceURL?.appendingPathComponent("python/bin/python3"),
           FileManager.default.isExecutableFile(atPath: inside.path) {
            return inside
        }
        return support.appendingPathComponent("venv/bin/python")
    }()

    private let process = Process()
    private let input = Pipe()
    private let output = Pipe()
    private let queue = DispatchQueue(label: "StemSplitterZ.helper")
    private var waiting: [Int: CheckedContinuation<Data, Error>] = [:]
    private var buffer = Data()
    private var number = 0
    private var ended = false

    /// The helper's code: inside the app, or in the project when run from Xcode.
    private static var source: String {
        if let inside = Bundle.main.resourceURL?.appendingPathComponent("helper"),
           FileManager.default.fileExists(atPath: inside.path) {
            return inside.path
        }
        return URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("helper").path
    }

    func start() throws {
        signal(SIGPIPE, SIG_IGN) // a helper that stopped must not take the app with it
        process.executableURL = Helper.python
        process.arguments = ["-m", "stemsplitterz", "helper"]
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONPATH"] = Helper.source
        environment["PYTHONUTF8"] = "1"
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin"
        process.environment = environment
        process.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser
        process.standardInput = input
        process.standardOutput = output
        // Earlier runs stay in the log, so a problem can be read after reopening the app.
        let size = (try? FileManager.default.attributesOfItem(atPath: Helper.log.path)[.size] as? Int) ?? nil
        if size == nil || size! > 2 << 20 {
            FileManager.default.createFile(atPath: Helper.log.path, contents: nil)
        }
        if let log = try? FileHandle(forWritingTo: Helper.log) {
            log.seekToEndOfFile()
            process.standardError = log
        }
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil }
            self?.queue.async { self?.receive(data) }
        }
        try process.run()
    }

    func stop() {
        try? input.fileHandleForWriting.close() // the helper leaves when its pipe closes
    }

    func ask<T: Decodable>(_ method: String, _ params: [String: Any] = [:], as type: T.Type = T.self) async throws -> T {
        let data: Data = try await withCheckedThrowingContinuation { continuation in
            queue.async {
                guard !self.ended else {
                    continuation.resume(throwing: Failure(code: "helper"))
                    return
                }
                self.number += 1
                let request: [String: Any] = ["id": self.number, "method": method, "params": params]
                do {
                    var line = try JSONSerialization.data(withJSONObject: request)
                    line.append(10)
                    self.waiting[self.number] = continuation
                    try self.input.fileHandleForWriting.write(contentsOf: line)
                } catch {
                    self.waiting[self.number] = nil
                    continuation.resume(throwing: Failure(code: "helper"))
                }
            }
        }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let reply = try decoder.decode(Reply<T>.self, from: data)
        if let result = reply.result { return result }
        throw Failure(code: reply.error ?? "internal")
    }

    /// On `queue`. Empty data means the helper has gone.
    private func receive(_ data: Data) {
        if data.isEmpty {
            ended = true
            let left = waiting
            waiting = [:]
            for (_, continuation) in left { continuation.resume(throwing: Failure(code: "helper")) }
            return
        }
        buffer.append(data)
        while let end = buffer.firstIndex(of: 10) {
            let line = Data(buffer[buffer.startIndex..<end])
            buffer = Data(buffer[buffer.index(after: end)...])
            if let head = try? JSONDecoder().decode(Head.self, from: line),
               let continuation = waiting.removeValue(forKey: head.id) {
                continuation.resume(returning: line)
            }
        }
    }
}
