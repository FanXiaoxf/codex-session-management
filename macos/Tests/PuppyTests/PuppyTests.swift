import Foundation
import XCTest
@testable import PuppyCore

final class PuppyTests: XCTestCase {
    private let line = """
    {"type":"snapshot","selected":null,"projects":[
      {"key":"a","label":"示例","count":1,"hint":""},
      {"key":"b","label":"Demo","count":0,"hint":""}
    ],"rows":[{"id":"x","token":"new","title":"检查 👋","project":"示例","project_key":"a",
    "status":"待回复","updated":10,"group":1,"evidence":"1 个问题","source":"本机"}],
    "alerts":[{"id":"x","token":"old"},{"id":"x","token":"new"}],"notice":"正常","error":""}
    """.replacingOccurrences(of: "\n", with: "")

    private func command(_ cmd: Command) throws -> [String: Any] {
        let encoded = try cmd.line()
        XCTAssertEqual(encoded.last, 10)
        return try XCTUnwrap(JSONSerialization.jsonObject(with: encoded) as? [String: Any])
    }

    func testStreamHandlesSplitEmojiAndCombinedPackets() throws {
        let message = #"{"type":"message","text":"过期","error":true}"#
        let data = Data((line + "\n" + message + "\n").utf8)
        for size in [1, 3, 32, data.count] {
            var reader = PacketReader()
            var packets = [Packet]()
            for offset in stride(from: 0, to: data.count, by: size) {
                try reader.read(data[offset..<min(offset + size, data.count)]) { packets.append($0) }
            }
            XCTAssertEqual(packets.count, 2)
            guard case .snapshot(let snap) = packets.first,
                  case .message("过期", true) = packets.last else {
                XCTFail("Wrong packet type")
                return
            }
            XCTAssertEqual(snap.rows(in: 0).first?.title, "检查 👋")
            XCTAssertEqual(snap.rows(in: 1).count, 1)
            XCTAssertTrue(snap.rows(in: 2).isEmpty)
            XCTAssertEqual(snap.alertRows.map(\.token), ["new"])
            let row = try XCTUnwrap(snap.alertRows.first)
            XCTAssertEqual(row.age(at: Date(timeIntervalSince1970: 130)), "2 分钟前")
            let jump = try command(.open(row.event))
            XCTAssertEqual(jump["op"] as? String, "open")
            XCTAssertEqual(jump["id"] as? String, "x")
            XCTAssertEqual(jump["token"] as? String, "new")
            XCTAssertEqual(try command(.dismiss(row.event))["op"] as? String, "dismiss")
        }
    }

    func testInvalidPacketsFailClosed() throws {
        var reader = PacketReader(limit: 5)
        try reader.read(Data("123".utf8)) { _ in XCTFail() }
        XCTAssertThrowsError(try reader.read(Data("456".utf8)) { _ in XCTFail() })
        for bad in [line.replacingOccurrences(of: #""selected":null,"#, with: ""),
                    #"{"type":"message","text":"bad","error":"true"}"#, #"{"type":"other"}"#] {
            XCTAssertThrowsError(try JSONDecoder().decode(Packet.self, from: Data(bad.utf8)))
        }
    }

    func testSources() throws {
        let packet = try command(.sources(["DSH", "WorkBuddy"], ticket: "switch"))
        XCTAssertEqual(packet["sources"] as? [String], ["DSH", "WorkBuddy"])
        XCTAssertEqual(packet["op"] as? String, "sources")
        XCTAssertEqual(packet["ticket"] as? String, "switch")
    }

    func testProjectDraftDistinguishesAllFromCurrent() throws {
        let snap = try JSONDecoder().decode(Snapshot.self, from: Data(line.utf8))
        var draft = ProjectDraft(snapshot: snap)
        let all = try command(draft.command)
        XCTAssertTrue(all["keys"] is NSNull)
        XCTAssertNotNil(all["ticket"] as? String)
        draft.toggle("b", projects: snap.projects)
        XCTAssertFalse(draft.all)
        XCTAssertEqual(try command(draft.command)["keys"] as? [String], ["a"])
        draft.toggle("b", projects: snap.projects)
        XCTAssertEqual(try command(draft.command)["keys"] as? [String], ["a", "b"])
        draft.keys = []
        XCTAssertFalse(draft.valid)
        let damaged = line.replacingOccurrences(of: "null", with: "[]")
        let empty = try JSONDecoder().decode(Snapshot.self, from: Data(damaged.utf8))
        XCTAssertFalse(ProjectDraft(snapshot: empty).valid)
    }

    func testAnchorAtEdgesAndOnNegativeDisplays() throws {
        let screen = CGRect(x: -1920, y: -60, width: 1920, height: 1040)
        let pill = CGRect(x: -1900, y: 930, width: 222, height: 46)
        let edge = Anchor(frame: pill, visible: screen, screen: 2, snap: true)
        XCTAssertEqual(edge, Anchor(x: 0, y: 1, screen: 2))
        let big = edge.frame(size: CGSize(width: 432, height: 600), in: screen)
        XCTAssertEqual(big.minX, screen.minX + 12)
        XCTAssertEqual(big.maxY, screen.maxY - 12)
        let free = Anchor(frame: pill, visible: screen, screen: 2, snap: false)
        XCTAssertEqual(free.frame(size: pill.size, in: screen).minX, pill.minX)
        XCTAssertEqual(try JSONDecoder().decode(Anchor.self, from: JSONEncoder().encode(free)), free)
        let tiny = CGRect(x: 0, y: 0, width: 400, height: 500)
        XCTAssertTrue(tiny.contains(edge.frame(size: big.size, in: tiny)))
    }
}
