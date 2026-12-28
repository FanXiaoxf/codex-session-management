// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "Pulse",
    platforms: [.macOS(.v13)],
    targets: [
        .target(name: "PulseCore"),
        .executableTarget(name: "Pulse", dependencies: ["PulseCore"]),
        .testTarget(name: "PulseTests", dependencies: ["PulseCore"])
    ]
)
