import Foundation
import PuppyCore
import Darwin

// macos/smoke.py creates the two temporary conversations. This mode has no
// window, no NSUserDefaults access, and never requests a deep link.
enum Smoke {
    private enum Stage { case initial, selected, dismissed, restored }

    static func run() -> Never {
        let env = ProcessInfo.processInfo.environment
        guard let home = env["PULSE_SMOKE_HOME"], !home.isEmpty, home == env["HOME"],
              env["CODEX_HOME"] == home + "/.codex", FileManager.default.currentDirectoryPath == home
        else { exit(2) }

        let worker = Bridge()
        var stage = Stage.initial
        var key = ""
        func fail(_ reason: String) -> Never {
            FileHandle.standardError.write(Data("Puppy smoke (\(stage)): \(reason)\n".utf8))
            worker.stop()
            exit(1)
        }
        worker.disconnected = { fail($0) }
        worker.receive = { packet in
            guard case .snapshot(let snap) = packet, snap.error.isEmpty else { fail("监听异常") }
            guard let ask = snap.rows.first(where: { $0.title == "检查浮窗" }),
                  ask.status == "待回复", ask.group == 1 else { fail("待回复行异常") }
            switch stage {
            case .initial:
                guard snap.selected == nil, snap.rows.count == 2, snap.projects.count == 2,
                      snap.rows(in: 2).first?.title == "Build package",
                      snap.alertRows == [ask] else { fail("快照异常") }
                key = ask.project_key
                stage = .selected
                worker.send(.select([key], ticket: "filter"))
            case .selected:
                guard snap.ticket == "filter" else { return }
                guard snap.selected == [key], snap.rows == [ask], snap.alertRows == [ask] else {
                    fail("筛选失败")
                }
                stage = .dismissed
                worker.send(.dismiss(ask.event))
            case .dismissed:
                guard snap.alerts.isEmpty else { return }
                guard snap.rows == [ask] else { fail("关闭提醒不应移除会话") }
                stage = .restored
                worker.send(.select(nil, ticket: "restore"))
            case .restored:
                guard snap.ticket == "restore" else { return }
                guard snap.selected == nil, snap.rows.count == 2, snap.alerts.isEmpty else {
                    fail("恢复范围失败")
                }
                worker.stop()
                print("Puppy smoke passed")
                exit(0)
            }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 20) { fail("超时") }
        worker.start()
        dispatchMain()
    }
}
