// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "Puppy",
    platforms: [.macOS(.v13)],
    targets: [
        .target(name: "PuppyCore"),
        .executableTarget(name: "Puppy", dependencies: ["PuppyCore"]),
        .testTarget(name: "PuppyTests", dependencies: ["PuppyCore"])
    ]
)
