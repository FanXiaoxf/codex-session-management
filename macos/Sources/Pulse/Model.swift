import SwiftUI
import PulseCore

@MainActor
final class Model: ObservableObject {
    @Published private(set) var snapshot = Snapshot.empty
    @Published private(set) var alerts = [Session]()
    @Published private(set) var alertIndex = 0
    @Published private(set) var failure = ""
    @Published private(set) var message = ""
    @Published private(set) var folded = false
    @Published var picking = false
    @Published var tab = 0
    @Published var privacy = UserDefaults.standard.bool(forKey: "privacy") {
        didSet { UserDefaults.standard.set(privacy, forKey: "privacy") }
    }

    var layout: (() -> Void)?
    var expandFromClick: (() -> Void)?
    private var bridge: Bridge?
    private var clearMessage: DispatchWorkItem?
    private var pendingTicket: String?

    var current: Session? {
        alerts.indices.contains(alertIndex) ? alerts[alertIndex] : nil
    }

    var problem: String { failure.isEmpty ? snapshot.error : failure }
    var canAct: Bool { pendingTicket == nil && problem.isEmpty && snapshot != .empty }

    func connect() {
        bridge?.stop()
        let worker = Bridge()
        bridge = worker
        failure = ""
        message = ""
        pendingTicket = nil
        snapshot = .empty
        picking = false
        alerts = []
        alertIndex = 0
        layout?()
        worker.receive = { [weak self] packet in self?.accept(packet) }
        worker.disconnected = { [weak self] problem in
            self?.failure = problem
            self?.pendingTicket = nil
            self?.setFolded(false)
        }
        worker.start()
    }

    func stop() { bridge?.stop() }

    func setFolded(_ value: Bool) {
        picking = false
        folded = value
        layout?()
    }

    func nextAlert() {
        if !alerts.isEmpty { alertIndex = (alertIndex + 1) % alerts.count }
    }

    func send(_ command: Command) {
        if case .refresh = command, !failure.isEmpty { connect(); return }
        guard failure.isEmpty else { return }
        if case .open = command, !canAct { return }
        if case .dismiss = command, !canAct { return }
        switch command {
        case .select(_, let ticket), .sources(_, let ticket):
            pendingTicket = ticket
            picking = false
            tab = 0
            // Until the authoritative selection arrives, expose no old rows.
            snapshot = .empty
            alerts = []
            alertIndex = 0
        default: break
        }
        bridge?.send(command)
    }

    private func accept(_ packet: Packet) {
        switch packet {
        case .snapshot(let value):
            if let pendingTicket, pendingTicket != value.ticket { return }
            pendingTicket = nil
            guard value != snapshot else { return }
            let old = current?.event
            let oldFirst = alerts.first?.event
            let hadAlert = current != nil
            snapshot = value
            alerts = value.alertRows
            if let old, oldFirst == alerts.first?.event,
               let position = alerts.firstIndex(where: { $0.event == old }) {
                alertIndex = position
            } else {
                alertIndex = 0
            }
            if folded && hadAlert != (current != nil) { layout?() }
        case .message(let text, let isError):
            if isError && folded { setFolded(false) }
            message = text
            clearMessage?.cancel()
            let clear = DispatchWorkItem { [weak self] in self?.message = "" }
            clearMessage = clear
            DispatchQueue.main.asyncAfter(deadline: .now() + 6, execute: clear)
        }
    }
}
