import SwiftUI
import PulseCore

@MainActor
struct ProjectPicker: View {
    @ObservedObject var model: Model
    let dragging: (Bool) -> Void
    @State private var draft: ProjectDraft
    @State private var query = ""

    init(model: Model, dragging: @escaping (Bool) -> Void) {
        self.model = model
        self.dragging = dragging
        _draft = State(initialValue: ProjectDraft(snapshot: model.snapshot))
    }

    private var projects: [Project] { model.snapshot.projects }
    private var keys: Set<String> { Set(projects.map(\.key)) }
    private var shown: [Project] {
        if model.privacy || query.isEmpty { return projects }
        return projects.filter {
            $0.label.localizedCaseInsensitiveContains(query) || $0.hint.localizedCaseInsensitiveContains(query)
        }
    }

    private var summary: String {
        let selection = projects.filter { draft.all || draft.keys.contains($0.key) }
        let total = selection.reduce(0) { $0 + $1.count }
        let missing = draft.all ? 0 : draft.keys.subtracting(keys).count
        if !draft.valid { return "请至少选一个项目" }
        return missing > 0 ? "已选 \(draft.keys.count) 个，\(missing) 个暂不可用" :
            "\(selection.count) 个项目 · \(total) 条会话"
    }

    private func row(_ project: Project) -> some View {
        let selected = draft.all || draft.keys.contains(project.key)
        let label = model.privacy ? "项目 \((projects.firstIndex(of: project) ?? 0) + 1)" : project.label
        return Button { draft.toggle(project.key, projects: projects) } label: {
            HStack(spacing: 12) {
                Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                    .foregroundColor(selected ? .blue : .secondary).font(.system(size: 17))
                VStack(alignment: .leading, spacing: 3) {
                    Text(label)
                    if !model.privacy && !project.hint.isEmpty {
                        Text(project.hint).truncationMode(.middle).foregroundColor(.secondary).font(.caption)
                    }
                }
                Spacer()
                Text("\(project.count) 条").font(.callout).foregroundColor(.secondary)
            }
            .lineLimit(1).frame(height: 49).padding(.horizontal, 14)
            .contentShape(Rectangle())
        }
        .accessibilityValue(Text(selected ? "已选" : "未选"))
    }

    var body: some View {
        let visible = shown
        VStack(spacing: 14) {
            Text("监控项目")
                .font(.system(size: 17, weight: .bold))
                .frame(maxWidth: .infinity).frame(height: 36)
                .overlay(DragArea(dragging: dragging))
                .overlay(alignment: .leading) {
                    IconButton(symbol: "chevron.left", label: "返回") { model.picking = false }
                }
            HStack {
                Text("全部项目").fontWeight(.semibold)
                Text("自动包含新增项目").foregroundColor(.secondary)
                Spacer()
                Toggle("全部项目", isOn: Binding(get: { draft.all }, set: { value in
                    draft.all = value
                    if !value { draft.keys = keys }
                })).labelsHidden().toggleStyle(.switch)
            }
            .padding(14)
            .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 14))
            HStack(spacing: 14) {
                HStack {
                    Image(systemName: "magnifyingglass").foregroundColor(.secondary)
                    TextField(model.privacy ? "隐藏名称时无法搜索" : "搜索项目", text: $query)
                        .textFieldStyle(.plain).disabled(model.privacy)
                }
                .padding(.horizontal, 10).frame(height: 32)
                .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 10))
                Button("全选当前") { draft.all = false; draft.keys = keys }
                Button("清空") { draft.all = false; draft.keys = [] }
            }
            .foregroundColor(.blue)
            ScrollView {
                LazyVStack(spacing: 0) {
                    if visible.isEmpty {
                        Text("没有匹配的项目").foregroundColor(.secondary).padding()
                    }
                    ForEach(visible) { project in
                        row(project)
                        if project.id != visible.last?.id { Divider().padding(.leading, 44) }
                    }
                }
                .background(Color(nsColor: .controlBackgroundColor))
                .clipShape(RoundedRectangle(cornerRadius: 16))
            }
            HStack(spacing: 12) {
                Text(summary).foregroundColor(draft.valid ? .secondary : .orange).lineLimit(1)
                Spacer()
                Button("取消") { model.picking = false }.padding(.horizontal, 8)
                Button("应用") { model.send(draft.command) }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.large)
                    .keyboardShortcut(.defaultAction)
                    .disabled(!draft.valid)
            }
        }
    }
}
