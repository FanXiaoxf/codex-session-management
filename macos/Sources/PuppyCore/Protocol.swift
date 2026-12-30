import Foundation

package struct EventID: Hashable, Decodable {
    package let id: String
    package let token: String
}

package struct Session: Identifiable, Equatable, Decodable {
    package let id, token, project, title, status, evidence, source: String
    package let provider: String?
    package var providerName: String { provider ?? "Codex" }
    package var clientName: String {
        providerName == "Claude Code" && ["桌面版", "VS Code", "终端"].contains(source)
            ? "Claude \(source)" : providerName
    }
    package let project_key: String
    package let updated: Int64
    package let group: Int

    package var event: EventID { EventID(id: id, token: token) }
    package var displayStatus: String { status == "本轮结束" && !["DSH", "Antigravity"].contains(providerName) ? "已完成" : status }

    package func age(at now: Date = Date()) -> String {
        let seconds = max(0, now.timeIntervalSince1970 - Double(updated))
        if updated <= 0 { return "时间未知" }
        if seconds < 60 { return "刚刚" }
        if seconds < 3600 { return "\(Int(seconds / 60)) 分钟前" }
        if seconds < 86400 { return "\(Int(seconds / 3600)) 小时前" }
        return "\(Int(seconds / 86400)) 天前"
    }
}

package struct Project: Identifiable, Equatable, Decodable {
    package let key, label, hint: String
    package let count: Int
    package var id: String { key }
}

package struct Snapshot: Equatable, Decodable {
    package let rows: [Session]
    package let projects: [Project]
    package let selected: [String]?
    package let sources: [String]?
    package let source_counts: [String: Int]?
    package let alerts: [EventID]
    package let notice, error: String
    package let ticket: String?

    package static let empty = Snapshot(rows: [], projects: [], selected: nil, sources: nil, source_counts: nil,
                                        alerts: [], notice: "正在连接…", error: "", ticket: nil)

    package func rows(in group: Int) -> [Session] {
        group == 0 ? rows : rows.filter { $0.group == group }
    }

    package var alertRows: [Session] {
        guard !alerts.isEmpty else { return [] }
        var byEvent = [EventID: Session]()
        for row in rows { byEvent[row.event] = row }
        return alerts.compactMap { byEvent[$0] }
    }
}

// Each line is a tagged union. "error" is a string in snapshots and a flag in messages.
package enum Packet: Decodable {
    case snapshot(Snapshot)
    case message(String, error: Bool)

    private enum Tag: String, Decodable { case snapshot, message }
    private enum Key: CodingKey { case type, text, error, selected }

    package init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: Key.self)
        switch try fields.decode(Tag.self, forKey: .type) {
        case .snapshot:
            // Missing selection must never be interpreted as explicit "follow all".
            guard fields.contains(.selected) else {
                throw DecodingError.keyNotFound(Key.selected, .init(
                    codingPath: decoder.codingPath, debugDescription: "Missing project selection"))
            }
            self = .snapshot(try Snapshot(from: decoder))
        case .message:
            self = .message(try fields.decode(String.self, forKey: .text),
                            error: try fields.decode(Bool.self, forKey: .error))
        }
    }
}

package enum Command: Encodable {
    case refresh, quit, select(Set<String>?, ticket: String), open(EventID), dismiss(EventID)
    case sources([String], ticket: String)

    private enum Key: CodingKey { case op, keys, id, token, ticket, sources }

    package func encode(to encoder: Encoder) throws {
        var fields = encoder.container(keyedBy: Key.self)
        switch self {
        case .refresh: try fields.encode("refresh", forKey: .op)
        case .quit: try fields.encode("quit", forKey: .op)
        case .sources(let names, let ticket):
            try fields.encode("sources", forKey: .op)
            try fields.encode(names, forKey: .sources)
            try fields.encode(ticket, forKey: .ticket)
        case .select(let keys, let ticket):
            try fields.encode("select", forKey: .op)
            try fields.encode(ticket, forKey: .ticket)
            // The bridge requires an explicit JSON null to follow future projects.
            try fields.encode(keys?.sorted(), forKey: .keys)
        case .open(let event), .dismiss(let event):
            if case .open = self {
                try fields.encode("open", forKey: .op)
            } else {
                try fields.encode("dismiss", forKey: .op)
            }
            try fields.encode(event.id, forKey: .id)
            try fields.encode(event.token, forKey: .token)
        }
    }

    package func line() throws -> Data {
        var data = try JSONEncoder().encode(self)
        data.append(0x0a)
        return data
    }
}

// Pipes deliver arbitrary chunks, including partial UTF-8 characters.
package struct PacketReader {
    private var pending = Data()
    private let decoder = JSONDecoder()
    private let limit: Int
    enum ReadError: Error { case oversized }

    package init(limit: Int = 16 * 1024 * 1024) { self.limit = limit }

    package mutating func read(_ bytes: Data, receive: (Packet) -> Void) throws {
        var cursor = bytes.startIndex
        while cursor < bytes.endIndex {
            let end = bytes[cursor...].firstIndex(of: 0x0a) ?? bytes.endIndex
            guard pending.count + (end - cursor) <= limit else { throw ReadError.oversized }
            pending.append(contentsOf: bytes[cursor..<end])
            if end == bytes.endIndex { break }
            if !pending.isEmpty {
                receive(try decoder.decode(Packet.self, from: pending))
                pending.removeAll(keepingCapacity: true)
            }
            cursor = end + 1
        }
    }
}
