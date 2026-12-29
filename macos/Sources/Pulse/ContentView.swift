import SwiftUI
import PulseCore

extension Session {
    var symbol: String {
        switch status {
        case "待审批": return "checkmark.shield"
        case "待回复", "待确认": return "questionmark.bubble"
        case "核实审批", "权限检查": return "shield"
        case "失败": return "exclamationmark.triangle"
        case "运行中", "重连中": return "waveform"
        case "本轮结束": return "checkmark.circle"
        case "已中断": return "stop.circle"
        default: return "questionmark.circle"
        }
    }

    var tint: Color {
        switch status {
        case "待审批", "核实审批", "权限检查": return .orange
        case "待回复", "待确认": return .purple
        case "失败": return .red
        case "运行中", "重连中": return .blue
        case "本轮结束": return .mint
        default: return .secondary
        }
    }

    func color(dark: Bool) -> Color {
        if !dark {
            switch status {
            case "待审批", "核实审批", "权限检查": return Color(red: 0.68, green: 0.32, blue: 0)
            case "本轮结束": return Color(red: 0, green: 0.47, blue: 0.36)
            default: break
            }
        }
        return tint
    }
}

struct Badge: View {
    let session: Session
    var body: some View {
        Image(systemName: session.symbol)
            .font(.system(size: 19, weight: .medium))
            .foregroundColor(session.tint)
            .frame(width: 38, height: 38)
            .background(session.tint.opacity(0.12), in: RoundedRectangle(cornerRadius: 12))
            .accessibilityHidden(true)
    }
}

struct IconButton: View {
    let symbol: String
    let label: String
    var action: () -> Void
    @State private var hover = false

    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 14, weight: .semibold))
                .frame(width: 30, height: 30)
                .background(Color.primary.opacity(hover ? 0.12 : 0.04), in: Circle())
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .onHover { hover = $0 }
        .accessibilityLabel(Text(label))
        .help(label)
    }
}

@MainActor
struct ContentView: View {
    @ObservedObject var model: Model
    let dragging: (Bool) -> Void
    @Environment(\.colorScheme) private var scheme: ColorScheme
    @AppStorage("theme") private var theme = "system"

    var body: some View {
        Group {
            if model.folded {
                Island(model: model, dragging: dragging)
                    .environment(\.colorScheme, .dark)
            } else {
                Group {
                    if model.picking {
                        ProjectPicker(model: model, dragging: dragging)
                    } else {
                        SessionsPanel(model: model, dragging: dragging)
                    }
                }
                .padding(16)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color(nsColor: .windowBackgroundColor))
                .clipShape(RoundedRectangle(cornerRadius: 24, style: .continuous))
                .overlay {
                    RoundedRectangle(cornerRadius: 24, style: .continuous)
                        .strokeBorder(Color.primary.opacity(0.10))
                        .allowsHitTesting(false)
                }
                .environment(\.colorScheme, theme == "system" ? scheme : (theme == "dark" ? .dark : .light))
            }
        }
        .font(.system(size: 13))
        .tint(.blue)
        .buttonStyle(.plain)
    }
}

@MainActor
private struct Island: View {
    @ObservedObject var model: Model
    let dragging: (Bool) -> Void

    private func count(_ group: Int, _ icon: String, _ color: Color, _ label: String) -> some View {
        let value = model.snapshot.rows(in: group).count
        return HStack(spacing: 5) {
            Image(systemName: icon).foregroundColor(color)
            Text(value > 99 ? "99+" : String(value)).monospacedDigit()
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text("\(label) \(value)"))
    }

    private var counters: some View {
        HStack(spacing: 14) {
            count(1, "bell", .orange, "待处理")
            count(2, "waveform", .blue, "运行中")
            count(3, "checkmark.circle", .mint, "已结束")
            Image(systemName: model.problem.isEmpty ? "chevron.down" : "exclamationmark.circle.fill")
                .foregroundColor(model.problem.isEmpty ? .secondary : .orange)
                .font(.system(size: 12))
        }
        .font(.system(size: 15, weight: .semibold))
        .lineLimit(1)
        .minimumScaleFactor(0.8)
        .padding(.horizontal, 8)
        .frame(maxWidth: .infinity)
        .frame(height: 46)
        .overlay(DragArea(dragging: dragging, click: { model.expandFromClick?() }))
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { model.expandFromClick?() }
        .help(model.problem.isEmpty ? "点击展开，拖动可移动" : model.problem)
    }

    var body: some View {
        let color = model.current?.tint ?? Color.white
        VStack(spacing: 0) {
            counters
            if let row = model.current {
                Divider().padding(.horizontal, 16)
                HStack(alignment: .top, spacing: 8) {
                    Button { model.send(.open(row.event)) } label: {
                        HStack(alignment: .top, spacing: 10) {
                            Badge(session: row)
                            VStack(alignment: .leading, spacing: 5) {
                                Text(model.privacy ? "已隐藏会话" : row.title)
                                    .font(.system(size: 15, weight: .semibold))
                                Text("\(row.displayStatus)  ·  \(row.providerName)" + (model.privacy ? "" : "  ·  \(row.project)"))
                                    .foregroundColor(color)
                                Label("打开会话", systemImage: "arrow.up.right").font(.callout).padding(.top, 4)
                            }
                            .lineLimit(1)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        }.contentShape(Rectangle())
                    }.disabled(!model.canAct)
                    VStack(alignment: .trailing, spacing: 10) {
                        IconButton(symbol: "xmark", label: "关闭当前提醒") { model.send(.dismiss(row.event)) }
                            .disabled(!model.canAct)
                        if model.alerts.count > 1 {
                            Button("\(model.alertIndex + 1)/\(model.alerts.count)  下一条") { model.nextAlert() }
                                .font(.system(size: 12, weight: .semibold)).monospacedDigit()
                                .padding(.horizontal, 10).frame(height: 28)
                                .background(Color.white.opacity(0.09), in: Capsule())
                        }
                    }.fixedSize()
                }
                .padding(.horizontal, 16).frame(maxHeight: .infinity)
            }
        }
        .foregroundColor(.white)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background {
            ZStack {
                Color(red: 0.11, green: 0.115, blue: 0.14)
                if model.current != nil {
                    RadialGradient(colors: [color.opacity(0.19), .clear],
                                   center: .leading, startRadius: 0, endRadius: 225)
                }
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: 23, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: 23, style: .continuous)
                .strokeBorder(color.opacity(model.current == nil ? 0.16 : 0.52), lineWidth: 1)
                .allowsHitTesting(false)
        }
    }
}
