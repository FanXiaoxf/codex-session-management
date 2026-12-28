import Foundation
import PulseCore

// Only the main queue owns the process lifecycle. Each direction has a separate
// queue so a slow scan or a full pipe can never stall AppKit.
final class Bridge {
    private let process = Process()
    private let input = Pipe()
    private let output = Pipe()
    private let writer = DispatchQueue(label: "pulse.input")
    private var stopped = false
    var receive: ((Packet) -> Void)?
    var disconnected: ((String) -> Void)?

    func start() {
        guard let executable = Bundle.main.object(forInfoDictionaryKey: "PulsePython") as? String,
              FileManager.default.isExecutableFile(atPath: executable),
              let resource = Bundle.main.resourceURL?.appendingPathComponent("backend"),
              FileManager.default.fileExists(atPath: resource.appendingPathComponent("pulse_bridge.py").path)
        else {
            fail("找不到 Python 或监听组件，请重新构建 Pulse。")
            return
        }

        var env = ProcessInfo.processInfo.environment
        let path = env["PATH"] ?? "/usr/bin:/bin"
        env["PATH"] = path + ":/opt/homebrew/bin:/usr/local/bin"
        process.environment = env
        process.executableURL = URL(fileURLWithPath: executable)
        process.currentDirectoryURL = resource
        process.arguments = ["-E", "-s", "-S", "-B", "-u", "-X", "utf8", "pulse_bridge.py"]
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
        } catch {
            fail("无法启动 Python，请检查安装后重新构建。")
            return
        }
        let reader = output.fileHandleForReading
        DispatchQueue.global(qos: .utility).async { [weak self] in
            var packets = PacketReader()
            do {
                while let chunk = try reader.read(upToCount: 65536), !chunk.isEmpty {
                    try packets.read(chunk) { packet in
                        DispatchQueue.main.async { [weak self] in
                            guard let self, !self.stopped else { return }
                            self.receive?(packet)
                        }
                    }
                }
                DispatchQueue.main.async { [weak self] in
                    self?.fail("会话监听已退出，请检查 Python 或重试。")
                }
            } catch {
                DispatchQueue.main.async { [weak self] in
                    self?.fail("无法读取会话状态，请检查组件版本。")
                }
            }
        }
    }

    func send(_ command: Command) {
        guard !stopped else { return }
        let handle = input.fileHandleForWriting
        writer.async { [weak self] in
            do {
                try handle.write(contentsOf: command.line())
            } catch {
                DispatchQueue.main.async { [weak self] in self?.fail("会话监听连接已断开。") }
            }
        }
    }

    private func fail(_ message: String) {
        guard !stopped else { return }
        stop()
        disconnected?(message)
    }

    func stop() {
        guard !stopped else { return }
        stopped = true
        let handle = input.fileHandleForWriting
        writer.async {
            if let data = try? Command.quit.line() { try? handle.write(contentsOf: data) }
            try? handle.close()
        }
        // Closing stdin also shuts the bridge down on app exit. Reap a stuck
        // child after a reconnect without blocking the UI or killing Codex.
        let child = process
        if child.isRunning {
            DispatchQueue.main.asyncAfter(deadline: .now() + 5) {
                if child.isRunning { child.terminate() }
            }
        }
    }
}
