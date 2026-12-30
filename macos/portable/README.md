# Mac 通用预览包

通用版支持 macOS 13 及以上的 Apple 芯片和 Intel 机型。DMG 和 ZIP 均包含 `Puppy.app`、内置的 Python 运行环境和[使用说明](使用说明.txt)。应用使用临时签名，未经 Apple 公证。

## 通过 GitHub Actions 构建

在 Actions 中手动运行 [Build macOS bundles](../../.github/workflows/macos.yml)。工作流从同一个临时签名的应用生成 DMG 和 ZIP，挂载镜像检查签名和内置 Python，然后将两个文件保存到 `puppy-macos` 构建产物中，保留 5 天。

## 在 Mac 上构建 DMG

需要 Xcode 命令行工具、Python 3.12 和 uv。在项目根目录运行以下命令，首次构建时用 uv 准备两种架构的独立解释器。

```bash
uvx --from 'uv==0.14.0' uv python install --no-bin --install-dir build/mac-python \
  cpython-3.12.13-macos-aarch64-none cpython-3.12.13-macos-x86_64-none
uv run --no-project --python 3.12 --with Pillow python -B macos/portable/package.py --dmg
```

已安装 Pillow 的 Python 3.12 环境可直接运行 `python3.12 -B macos/portable/package.py --dmg`。脚本用系统 Clang 编译两种架构，签名并验证监听器和应用，再用 `hdiutil` 创建和校验磁盘镜像。

- 本机使用时，在访达中双击 `dist/Puppy.app` 即可启动。
- 分享时，发送 `dist/Puppy-0.9.0-macOS-Universal.dmg`。对方打开镜像，将 `Puppy.app` 拖入「应用程序」即可安装。

省略 `--dmg` 可生成 `dist/Puppy-0.9.0-macOS-Universal.zip`。

## 在 Windows 上构建

本次构建使用 Python 3.12、Pillow、Zig 0.14.1、uv 管理的 CPython 3.12.13 和 [apple-codesign 0.29.0](https://github.com/indygreg/apple-platform-rs/releases/tag/apple-codesign%2F0.29.0)。在项目根目录准备好以下构建依赖。

1. 按[源码版说明](../../README.md#源码版)准备项目的 Python 3.12 虚拟环境。用 `uv pip install --python .venv\Scripts\python.exe Pillow` 安装图标处理依赖，再用 `uv pip install --python .venv\Scripts\python.exe --target build/mac-tools ziglang==0.14.1` 准备编译器。
2. 用 `uv python install --no-bin --install-dir build/mac-python cpython-3.12.13-macos-aarch64-none cpython-3.12.13-macos-x86_64-none` 准备 Mac 运行文件。使用两个完整版本目录里的 `bin/python3.12`，不依赖版本别名或符号链接。使用的是含内置 SQLite 模块的独立解释器。
3. 将核验过的 Windows 版 `rcodesign.exe` 放入 `build/mac-sign` 下，或通过 `--signer` 指定其位置。
4. 执行 `.\Puppy-Python.cmd -B macos/portable/package.py`。程序分别编译两种架构并将它们合为通用可执行文件。编译时使用的框架声明仅用于链接，运行时由 Mac 提供系统框架。

脚本只打包列出的后端和本地界面文件。它为应用做临时签名，检查两种架构的代码页、资源清单与 ZIP 完整性。此过程不使用开发者证书或 Apple 公证服务。更新 Python 运行文件后需重新核对静态模块和动态库依赖。

## Mac 上的验证

打开 DMG 或解压 ZIP，在 `Puppy.app` 所在目录运行以下命令并实测双击启动。

```sh
codesign --verify --deep --strict --verbose=2 Puppy.app
lipo -archs Puppy.app/Contents/MacOS/Puppy
lipo -archs Puppy.app/Contents/Helpers/PuppyMonitor
```

检查首次展开、菜单栏找回、胶囊拖动、筛选保存、点击跳转以及退出时监听进程是否结束。Windows 上的 WebKit 模拟会话测试无法覆盖 AppKit 窗口行为、系统签名检查或实际的 Codex 链接处理。
