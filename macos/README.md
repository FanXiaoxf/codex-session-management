# Puppy for Mac · 源码预览版

需要可分发的 DMG 或 ZIP 时，按[通用版打包说明](portable/README.md)构建。通用版采用 AppKit 和 WebKit，内置 Python，支持 Apple 芯片和 Intel，详见[便携版说明](portable/使用说明.txt)。下面介绍的是独立的 SwiftUI 源码版本。

在「… → 会话来源」勾选 Codex、DSH、WorkBuddy、Claude Code 或 Antigravity。默认只启用 Codex。需要只保留另一个来源时，先开启它，再取消 Codex。来源偏好保存在 `~/Library/Application Support/Puppy/sources.json`。

Antigravity 支持桌面版 Agent Manager。默认读取 `~/.gemini/antigravity/conversation_summaries.db`，可用 `ANTIGRAVITY_HOME` 指定该文件所在目录。点击条目唤起应用，按 ⌘K 搜索会话标题。

Claude Code 读取 `~/.claude/projects` 的主会话，并合并 `~/Library/Application Support/Claude` 和 `Claude-3p` 下的 Code 会话索引。自定义目录时分别设置 `CLAUDE_CONFIG_DIR` 与 `CLAUDE_DESKTOP_HOME`。桌面版通过会话链接请求打开，VS Code 创建的会话优先通过扩展打开，终端恢复需要安装 `claude` 命令并允许系统打开终端。

本版在 Windows 上开发，已验证 Python 会话读取、筛选和提醒逻辑，Swift 源文件已做语法解析。**尚未在 Mac 上编译或运行原生界面**。源码包中不含预编译的应用或 Python 解释器。

## 在 Mac 上启动

需要 macOS 13 或更新版本、Swift 5.9 或更新版本的 Apple 开发工具（例如 Xcode 15 及以上）、带 SQLite 的 Python 3.12。使用本机架构编译，无第三方 Swift 包和 Python 包。先在要使用的客户端创建本地会话。

解压后打开终端，输入 `cd `，把包含 `pulse.py` 的文件夹拖入终端，按回车。检查工具版本并构建。

```bash
xcrun swift --version
python3.12 --version
python3.12 -B macos/build.py --check --run
```

- `--check` 先执行 Swift 单元测试。日常构建可双击根目录的 `Puppy-Mac.command` 或运行 `python3.12 -B pulse.py`。
- 每次构建都会生成本机临时签名，检查签名，再让原生程序读取独立的模拟数据库。程序会筛选项目、关闭提醒并恢复范围。通过后，应用会放到 `macos/dist/Puppy.app`。下次可以直接双击该应用。
- 应用使用构建时的 Python 绝对路径。移动解释器、删除虚拟环境或修改代码后，请退出 Puppy 再构建。此包只供本机构建使用，未经开发者签名和公证。
- `Puppy-Mac.command` 优先使用项目中的 `.venv/bin/python`，否则调用 `python3.12`。可用 `uv venv --python 3.12 .venv` 准备环境，再用 `source .venv/bin/activate` 激活。不需要 Tk。找不到 `xcrun` 时，可先安装 Apple 开发工具。

## 使用浮窗

| 操作 | 效果 |
| --- | --- |
| 点击双箭头或按 Esc | 收成胶囊。铃铛、波形和对勾分别统计待处理、运行中、已结束。点击胶囊展开 |
| 拖动胶囊或标题空白处 | 移动窗口并记住位置。靠边松手可吸附，按住 Option 松手跳过吸附 |
| 点击「全部项目」 | 搜索、勾选后应用。「全部项目」会跟踪未来新增项目，「全选当前」只保存现有清单。Esc 放弃草稿 |
| 点击会话或提醒 | 重新核对会话后，向 Codex 或 WorkBuddy 请求打开聊天，Claude Code 尝试恢复会话。DSH 只唤起主窗口。点击「下一条」切换提醒，× 只关闭当前提醒 |
| 点击眼睛或更多菜单 | 隐藏标题和项目名，切换外观、减少动态效果或关闭吸附。隐藏名称时项目搜索停用 |
| 点击菜单栏波形图标 | 找回浮窗、移到当前屏幕、重新连接或退出。Puppy 不在 Dock 中显示 |

浮窗收起时，新提醒会展开为卡片。未解决的问题或权限请求在跳转后保留。关闭卡片不会代替处理请求。Windows 版的自动避让输入光标、审批实验面板尚未移植。

## 本地数据和故障排查

- 默认读取 `~/.codex`。如需自定义目录，从终端运行 `CODEX_HOME="/absolute/path" python3.12 -B macos/build.py --run`。从 Finder 启动通常不会继承终端里的自定义变量。
- 从旧版升级且尚无 Puppy 数据目录时，继续使用 `~/Library/Application Support/Pulse` 中的项目和来源设置。
- DSH、WorkBuddy 的数据目录分别为 `~/.dsh` 和 `~/.workbuddy`，可用 `DSH_HOME` 和 `WORKBUDDY_HOME` 指定。监控项目保存在 `~/Library/Application Support/Puppy/projects.json`，只存项目路径摘要和筛选条件。外观、位置和隐私选项由 macOS 用户偏好保存。隐私模式只控制显示。监听进程只读已启用的索引，不自动注册 Hook 或执行审批。
- 列表依赖 `sqlite/codex.db` 的本机桌面目录和 `state_5.sqlite` 中的未归档线程。缺少 `thread_history_1.sqlite` 时，本轮状态可能只显示「待核实」或「未知」。这些索引会随 Codex 版本变化。桌面端缺少共享通道或本机没有 `codex` 命令时，实时审批提示可能不完整，请保留官方通知。
- 同步报错时先确认 Codex 桌面端已有本地会话，再点击刷新。可以在源码目录运行 `python3.12 -B pulse.py --summary` 检查统计。项目设置损坏时会暂时隐藏全部会话，请在右上角重新选择。
- 点击跳转时，系统接收 `codex://threads/…` 只表明链接已交给系统。请在 Codex 核对实际打开的聊天。如果点击无效，先确认安装了可处理该链接的桌面端。

## 复测

在项目根目录运行以下命令。前两条使用模拟数据，最后一条单独复测已有的应用包。测试不会发送消息、批准请求或改动真实的项目选择。

```bash
python3.12 -B -m unittest discover
python3.12 -B macos/build.py --check
python3.12 -B macos/smoke.py macos/dist/Puppy.app
```

Mac 实机还需要核对以下行为。

1. 在两个项目中分别打开一个本地会话。对照标题、状态和数量，再仅选择其中一个，退出重开后确认范围不变。
2. 折叠浮窗，在 Codex 正常使用时观察提问和结束提醒。验证点击后进入正确聊天，问题在回答之前保留，提醒出现时编辑器仍能输入。
3. 拖至屏幕边缘、切换桌面与外接显示器。检查搜索框输入、Esc、深浅色、隐私显示、减少动态效果和菜单栏找回。
4. 退出 Puppy 后确认该应用的监听子进程结束，Codex 仍能正常工作。
