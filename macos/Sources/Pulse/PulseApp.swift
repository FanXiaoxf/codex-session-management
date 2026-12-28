import AppKit
import QuartzCore
import SwiftUI
import PulseCore
import Darwin

@main
struct PulseApp {
    @MainActor static func main() {
        signal(SIGPIPE, SIG_IGN)
        if CommandLine.arguments.contains("--smoke-test") { Smoke.run() }
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.setActivationPolicy(.accessory)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}

private final class Panel: NSPanel {
    var interactive = true
    override var canBecomeKey: Bool { interactive }
    override var canBecomeMain: Bool { false }
}

private final class Surface: NSHostingView<ContentView> {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

private extension NSScreen {
    var number: UInt32? {
        (deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value
    }
}

@MainActor
private final class AppDelegate: NSObject, NSApplicationDelegate {
    private let model = Model()
    private let panel = Panel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel],
                              backing: .buffered, defer: false)
    private let status = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private let defaults = UserDefaults.standard
    private var anchor = PulseCore.Anchor()
    private var dragging = false
    private var keyboard: Any?

    func applicationDidFinishLaunching(_ notification: Notification) {
        if let saved = defaults.data(forKey: "position"),
           let position = try? JSONDecoder().decode(PulseCore.Anchor.self, from: saved) {
            anchor = position
        }
        panel.title = "Pulse"
        panel.isFloatingPanel = true
        panel.level = .floating
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.isMovable = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        panel.animationBehavior = .none
        let surface = Surface(rootView: ContentView(model: model, dragging: { [weak self] active in
            self?.dragging = active
            if !active { self?.dropped() }
        }))
        surface.sizingOptions = []
        surface.wantsLayer = true
        panel.contentView = surface
        model.layout = { [weak self] in self?.layout(animate: true) }
        model.expandFromClick = { [weak self] in self?.expand() }
        setupMenu()
        keyboard = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self, event.window === self.panel, event.keyCode == 53 else { return event }
            if self.model.picking { self.model.picking = false }
            else { self.model.setFolded(true) }
            return nil
        }
        model.setFolded(defaults.bool(forKey: "folded"))
        panel.orderFrontRegardless()
        model.connect()
    }

    private func setupMenu() {
        status.button?.image = NSImage(systemSymbolName: "waveform", accessibilityDescription: "Pulse")
        status.button?.toolTip = "Pulse"
        let menu = NSMenu()
        for (name, action) in [("展开会话", #selector(expand)), ("收起为胶囊", #selector(fold)),
                               ("移到当前屏幕", #selector(reset)), ("重新连接", #selector(reconnect))] {
            menu.addItem(withTitle: name, action: action, keyEquivalent: "").target = self
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "退出 Pulse", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        status.menu = menu
    }

    @objc private func expand() {
        model.setFolded(false)
        panel.makeKeyAndOrderFront(nil)
    }
    @objc private func fold() { model.setFolded(true) }
    @objc private func reconnect() { model.connect() }

    @objc private func reset() {
        let screen = NSScreen.screens.first { $0.frame.contains(NSEvent.mouseLocation) } ?? NSScreen.main
        anchor = PulseCore.Anchor(screen: screen?.number)
        savePosition()
        expand()
    }

    private func savePosition() {
        if let data = try? JSONEncoder().encode(anchor) { defaults.set(data, forKey: "position") }
    }

    private func dropped() {
        guard let screen = NSScreen.screens.first(where: { $0.frame.contains(NSEvent.mouseLocation) })
                ?? panel.screen ?? NSScreen.main else { return }
        anchor = PulseCore.Anchor(frame: panel.frame, visible: screen.visibleFrame, screen: screen.number,
                                  snap: !NSEvent.modifierFlags.contains(.option) && !defaults.bool(forKey: "disableSnap"))
        savePosition()
        layout(animate: false)
    }

    private func layout(animate: Bool) {
        guard !dragging, let screen = NSScreen.screens.first(where: { $0.number == anchor.screen })
                ?? panel.screen ?? NSScreen.main else { return }
        if anchor.screen == nil { anchor.screen = screen.number }
        panel.interactive = !model.folded
        let size: CGSize
        if model.folded {
            size = model.current == nil ? CGSize(width: 222, height: 46) : CGSize(width: 340, height: 144)
            if panel.isKeyWindow {
                panel.orderOut(nil)
                panel.orderFrontRegardless()
            }
        } else {
            size = CGSize(width: 432, height: 600)
        }
        defaults.set(model.folded, forKey: "folded")
        let frame = anchor.frame(size: size, in: screen.visibleFrame)
        if animate && panel.isVisible && frame.size != panel.frame.size &&
            !defaults.bool(forKey: "reduceMotion") && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
            let fade = CATransition()
            fade.type = .fade
            fade.duration = 0.18
            panel.contentView?.layer?.add(fade, forKey: "pulse")
        }
        panel.setFrame(frame, display: true)
        panel.invalidateShadow()
    }

    func applicationDidChangeScreenParameters(_ notification: Notification) { layout(animate: false) }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        expand()
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let keyboard { NSEvent.removeMonitor(keyboard) }
        model.stop()
    }
}

// Moving only by the title or capsule leaves the list, search and controls clickable.
struct DragArea: NSViewRepresentable {
    var dragging: (Bool) -> Void
    var click: (() -> Void)? = nil

    func makeNSView(context: Context) -> Handle { Handle() }
    func updateNSView(_ view: Handle, context: Context) {
        view.dragging = dragging
        view.click = click
    }

    final class Handle: NSView {
        var dragging: ((Bool) -> Void)?
        var click: (() -> Void)?
        private var start = CGPoint.zero
        private var origin = CGPoint.zero
        private var moved = false

        override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
        override func mouseDown(with event: NSEvent) {
            guard let window else { return }
            start = NSEvent.mouseLocation
            origin = window.frame.origin
            moved = false
        }

        override func mouseDragged(with event: NSEvent) {
            let point = NSEvent.mouseLocation
            let dx = point.x - start.x, dy = point.y - start.y
            guard moved || hypot(dx, dy) > 4 else { return }
            if !moved { dragging?(true) }
            moved = true
            window?.setFrameOrigin(CGPoint(x: origin.x + dx, y: origin.y + dy))
        }

        override func mouseUp(with event: NSEvent) {
            if moved { dragging?(false) } else { click?() }
        }
    }
}
