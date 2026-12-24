// swift-tools-version: 6.2
import PackageDescription

// The parts of the app without screens, so that their tests also run on Linux: swift test. The app itself is built
// from project.yml and compiles the same files.
let package = Package(
    name: "BusinessConnectorCore",
    platforms: [.iOS("17.4"), .macOS(.v14)],
    dependencies: [
        .package(url: "https://github.com/groue/GRDB.swift.git", exact: "7.12.1"),
        .package(url: "https://github.com/apple/swift-crypto.git", from: "4.0.0"),  // Linux only
    ],
    targets: [
        .target(
            name: "BusinessConnectorCore",
            dependencies: [
                .product(name: "GRDB", package: "GRDB.swift"),
                .product(name: "Crypto", package: "swift-crypto", condition: .when(platforms: [.linux])),
            ],
            path: "Core",
            swiftSettings: [.treatAllWarnings(as: .error)]
        ),
        .testTarget(
            name: "BusinessConnectorCoreTests", dependencies: ["BusinessConnectorCore"], path: "Tests/Core",
            exclude: ["kept-1.json"]
        ),
    ],
    swiftLanguageModes: [.v6]
)
