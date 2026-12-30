import SwiftUI
import PuppyCore

@MainActor
struct SessionsPanel: View {
    @ObservedObject var model: Model
    let dragging: (Bool) -> Void
    @AppStorage("theme") private var theme = "system"
    @AppStorage("disableSnap") private var disableSnap = false
    @AppStorage("reduceMotion") private var reduceMotion = false
    @Environment(\.colorScheme) private var scheme: ColorScheme
    @Environment(\.accessibilityReduceMotion) private var systemReduceMotion: Bool
    private let tabs = ["全部", "待处理", "运行中", "已结束"]

    private var header: some View {
        HStack(spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: "waveform").foregroundColor(.blue)
                Text("Puppy")
                Spacer()
            }
            .font(.system(size: 23, weight: .bold))
            .frame(height: 40)
            .overlay(DragArea(dragging: dragging))
            Button { model.picking = true } label: {
                HStack(spacing: 8) {
                    Image(systemName: "folder")
                    Text(model.snapshot.selected.map { "已选 \($0.count) 个项目" } ?? "全部项目")
                        .fontWeight(.semibold)
                    Image(systemName: "chevron.down").font(.caption)
                }
                .padding(.horizontal, 14)
                .frame(height: 34)
                .background(Color(nsColor: .controlBackgroundColor), in: Capsule())
            }.disabled(!model.failure.isEmpty || model.snapshot == .empty)
            IconButton(symbol: "chevron.up.2", label: "收起为胶囊 (Esc)") { model.setFolded(true) }
        }
    }

    private var filters: some View {
        HStack(spacing: 2) {
            ForEach(tabs.indices, id: \.self) { index in
                let active = model.tab == index
                Button {
                    withAnimation(reduceMotion || systemReduceMotion ? nil : .easeOut(duration: 0.14)) {
                        model.tab = index
                    }
                } label: {
                    HStack(spacing: 5) {
                        Text(tabs[index]).fontWeight(.semibold)
                        Text(String(model.snapshot.rows(in: index).count))
                            .monospacedDigit().font(.caption)
                            .foregroundColor(index == 1 ? .orange : (active ? .blue : .secondary))
                    }
                    .lineLimit(1).minimumScaleFactor(0.75)
                    .frame(maxWidth: .infinity).frame(height: 31)
                    .foregroundColor(active ? .primary : .secondary)
                    .background(active ? Color(nsColor: .controlBackgroundColor) : .clear,
                                in: RoundedRectangle(cornerRadius: 9))
                    .contentShape(Rectangle())
                }
            }
        }
        .padding(3)
        .background(Color.primary.opacity(0.07), in: RoundedRectangle(cornerRadius: 12))
    }

    @ViewBuilder private var list: some View {
        let data = model.snapshot
        let rows = data.rows(in: model.tab)
        if rows.isEmpty {
            VStack(spacing: 10) {
                Image(systemName: model.problem.isEmpty ? "tray" : "exclamationmark.triangle")
                    .font(.system(size: 28))
                if !model.problem.isEmpty {
                    Text(model.problem)
                    Text(data.selected == [] ? "点击右上角重新选择项目。" : "请在「…」检查会话来源和本机索引。")
                        .font(.callout)
                } else {
                    Text(data.rows.isEmpty ? data.notice : "暂无「\(tabs[model.tab])」会话")
                }
            }
            .multilineTextAlignment(.center)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .foregroundColor(.secondary)
        } else {
            TimelineView(.periodic(from: .now, by: 30)) { context in
                ScrollView {
                    LazyVStack(spacing: 0) {
                        ForEach(rows) { row in
                            Button { model.send(.open(row.event)) } label: {
                                SessionCell(row: row, privacy: model.privacy, now: context.date)
                            }
                            .disabled(!model.canAct)
                            .help(row.providerName == "Antigravity" ? "打开 Agent Manager 后按 ⌘K 搜索会话" :
                                row.providerName == "DSH" ? "点击打开 DSH 主窗口" : "\(row.source) · \(row.evidence)")
                            if row.id != rows.last?.id { Divider().padding(.leading, 64) }
                        }
                    }
                    .background(Color(nsColor: .controlBackgroundColor))
                    .clipShape(RoundedRectangle(cornerRadius: 17, style: .continuous))
                }
                .id(model.tab)
            }
        }
    }

    private var options: some View {
        Menu {
            Menu("会话来源") {
                let selected = model.snapshot.sources ?? ["Codex"]
                ForEach(["Codex", "DSH", "WorkBuddy", "Claude Code", "Antigravity"], id: \.self) { name in
                    let visible = model.snapshot.rows.filter { $0.providerName == name }.count
                    let total = model.snapshot.source_counts?[name] ?? visible
                    let label = total > visible ? "\(name) · 显示 \(visible) / \(total) 条" : name
                    Toggle(label, isOn: Binding(get: { selected.contains(name) }, set: { enabled in
                        let names = enabled ? selected + [name] : selected.filter { $0 != name }
                        if !names.isEmpty { model.send(.sources(names, ticket: UUID().uuidString)) }
                    }))
                    .disabled(selected == [name])
                }
            }.disabled(model.snapshot == .empty || !model.failure.isEmpty)
            Divider()
            Picker("外观", selection: $theme) {
                Text("跟随系统").tag("system")
                Text("浅色").tag("light")
                Text("深色").tag("dark")
            }
            Toggle("边缘吸附", isOn: Binding(get: { !disableSnap }, set: { disableSnap = !$0 }))
            Toggle("减少动态效果", isOn: $reduceMotion)
            Divider()
            Button("重新连接") { model.connect() }
            Button("退出 Puppy") { NSApp.terminate(nil) }.keyboardShortcut("q")
        } label: {
            Image(systemName: "ellipsis").font(.system(size: 15, weight: .semibold))
                .frame(width: 28, height: 28)
        }
        .menuStyle(.borderlessButton).menuIndicator(.hidden)
        .fixedSize()
        .help("更多选项")
    }

    @ViewBuilder private var status: some View {
        if !model.message.isEmpty {
            Text(model.message).foregroundColor(.orange).help(model.message)
        } else if !model.problem.isEmpty {
            Text(model.problem).foregroundColor(.orange).help(model.problem)
        } else if let row = model.current {
            Button { model.send(.open(row.event)) } label: {
                Label("\(model.alerts.count) 条提醒 · \(row.displayStatus)", systemImage: "bell.fill")
                    .foregroundColor(row.color(dark: scheme == .dark))
            }
            .help("打开当前提醒的会话")
        } else {
            HStack(spacing: 6) {
                Circle().fill(model.snapshot == .empty ? Color.secondary : .mint).frame(width: 7, height: 7)
                Text(model.snapshot.notice).foregroundColor(.secondary).help(model.snapshot.notice)
            }
        }
    }

    var body: some View {
        VStack(spacing: 13) {
            header
            filters
            list
            HStack(spacing: 8) {
                status.lineLimit(1).font(.callout)
                Spacer(minLength: 4)
                IconButton(symbol: "arrow.clockwise", label: "刷新") { model.send(.refresh) }
                IconButton(symbol: model.privacy ? "eye.slash" : "eye", label: model.privacy ? "显示名称" : "隐藏名称") {
                    model.privacy.toggle()
                }
                options
            }
        }
    }
}

private struct SessionCell: View {
    let row: Session
    let privacy: Bool
    let now: Date
    @State private var hovered = false
    @Environment(\.colorScheme) private var scheme: ColorScheme

    var body: some View {
        HStack(spacing: 12) {
            Badge(session: row)
            VStack(alignment: .leading, spacing: 5) {
                Text(privacy ? "已隐藏会话" : row.title).font(.system(size: 15, weight: .semibold))
                Text("\(row.clientName)  ·  " + (privacy ? row.age(at: now) : "\(row.project)  ·  \(row.age(at: now))"))
                    .foregroundColor(.secondary).font(.callout)
            }
            .lineLimit(1).frame(maxWidth: .infinity, alignment: .leading)
            Text(row.displayStatus)
                .font(.system(size: 13, weight: .semibold))
                .foregroundColor(row.color(dark: scheme == .dark)).fixedSize()
            Image(systemName: "chevron.right").font(.caption).foregroundColor(.secondary)
        }
        .padding(.horizontal, 14).frame(height: 67)
        .background(hovered ? Color.blue.opacity(0.08) : .clear)
        .contentShape(Rectangle())
        .onHover { hovered = $0 }
    }
}
