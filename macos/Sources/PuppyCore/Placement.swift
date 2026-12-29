import Foundation

// Fraction of the usable travel on the current display. A corner remains a corner
// when the capsule changes size or when a monitor is unplugged.
package struct Anchor: Codable, Equatable {
    package var x, y: CGFloat
    package var screen: UInt32?

    package init(x: CGFloat = 0.85, y: CGFloat = 1, screen: UInt32? = nil) {
        self.x = x
        self.y = y
        self.screen = screen
    }

    package func frame(size: CGSize, in visible: CGRect) -> CGRect {
        let area = visible.insetBy(dx: 12, dy: 12)
        let w = min(size.width, area.width), h = min(size.height, area.height)
        return CGRect(x: (area.minX + (area.width - w) * min(1, max(0, x))).rounded(),
                      y: (area.minY + (area.height - h) * min(1, max(0, y))).rounded(),
                      width: w, height: h)
    }

    package init(frame: CGRect, visible: CGRect, screen: UInt32?, snap: Bool) {
        let area = visible.insetBy(dx: 12, dy: 12)
        func position(_ offset: CGFloat, _ distance: CGFloat) -> CGFloat {
            guard distance > 0 else { return 0.5 }
            if snap && min(offset, distance - offset) <= 20 {
                return offset < distance / 2 ? 0 : 1
            }
            return min(1, max(0, offset / distance))
        }
        self.init(x: position(frame.minX - area.minX, area.width - frame.width),
                  y: position(frame.minY - area.minY, area.height - frame.height), screen: screen)
    }
}

package struct ProjectDraft {
    package var all: Bool
    package var keys: Set<String>

    package init(snapshot: Snapshot) {
        all = snapshot.selected == nil
        keys = Set(snapshot.selected ?? snapshot.projects.map(\.key))
    }

    package mutating func toggle(_ key: String, projects: [Project]) {
        if all { keys = Set(projects.map(\.key)) }
        all = false
        if !keys.insert(key).inserted { keys.remove(key) }
    }

    package var valid: Bool { all || !keys.isEmpty }
    package var command: Command { .select(all ? nil : keys, ticket: UUID().uuidString) }
}
