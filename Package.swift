// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "StemSplitterZ",
    platforms: [.macOS(.v14)],
    targets: [
        .target(
            name: "CStemSplitterZAudio",
            linkerSettings: [
                .linkedFramework("CoreAudio"),
                .linkedFramework("AudioToolbox"),
                .linkedFramework("CoreFoundation"),
            ]
        ),
        .executableTarget(name: "StemSplitterZ", dependencies: ["CStemSplitterZAudio"]),
    ],
    cLanguageStandard: .c11
)
