import AppKit
import SwiftUI
import UniformTypeIdentifiers

final class AppDelegate: NSObject, NSApplicationDelegate {
    var willQuit: (() -> Void)?

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Needed when started from Xcode or `swift run`, outside an app bundle.
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ notification: Notification) { willQuit?() }
}

@main
@MainActor
struct StemSplitterZApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var model = AppModel()
    @State private var keys: Any?
    @State private var swipes: Any?

    var body: some Scene {
        Window("StemSplitterZ", id: "main") {
            ContentView()
                .environmentObject(model)
                .frame(minWidth: 960, minHeight: 620)
                .onAppear {
                    model.begin()
                    let model = self.model
                    delegate.willQuit = { MainActor.assumeIsolated { model.quit() } }
                    listenForKeys()
                }
                .onOpenURL { model.split($0) }
        }
        .defaultSize(width: 1120, height: 860)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button(model.t("Buka lagu…", "Open Song…")) { chooseSong(model) }
                    .keyboardShortcut("o")
            }
            CommandMenu(model.t("Bahasa", "Language")) {
                Button("Bahasa Indonesia") { model.setLanguage("id") }
                Button("English") { model.setLanguage("en") }
            }
        }
    }

    /// Single-key shortcuts, except while someone is typing a name.
    private func listenForKeys() {
        guard keys == nil else { return }
        let model = self.model
        keys = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            let handled = MainActor.assumeIsolated { handleKey(event, model) }
            return handled ? nil : event
        }
        // A sideways swipe moves a zoomed-in view along the song; up and down still scroll the page.
        swipes = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel) { event in
            let handled = MainActor.assumeIsolated { () -> Bool in
                guard model.screen == .mixer, model.zoom > 1,
                      abs(event.scrollingDeltaX) > abs(event.scrollingDeltaY) * 1.5 else { return false }
                let points = event.hasPreciseScrollingDeltas ? event.scrollingDeltaX : event.scrollingDeltaX * 10
                model.pan(to: model.viewStart - Double(points) / 900 * model.window.span)
                return true
            }
            return handled ? nil : event
        }
    }
}

@MainActor
private func handleKey(_ event: NSEvent, _ model: AppModel) -> Bool {
    let toStart = event.keyCode == 36 || event.keyCode == 76 // Return, and Enter on a number pad
    guard model.screen == .mixer, !event.isARepeat,
          !model.preview || event.charactersIgnoringModifiers == " " || toStart,
          event.modifierFlags.intersection([.command, .control, .option]).isEmpty,
          !(NSApp.keyWindow?.firstResponder is NSTextView),
          let key = event.charactersIgnoringModifiers?.lowercased() else { return false }
    if toStart {
        model.seek(0) // back to the beginning; playing goes on from there
        return true
    }
    if event.keyCode == 53, model.clip != nil { // Esc
        model.removeClip()
        return true
    }
    switch key {
    case " ": if model.clip != nil { model.toggleClipPreview() } else { model.togglePlay() }
    case "c": model.addCue()
    case "r": model.addCueAndRecord()
    case "l": model.toggleLoop()
    case "m": model.toggleClick()
    case "v": model.toggleVoice()
    case "t": model.tapTempo()
    case "[": model.want(speed: model.wanted.speed - 5)
    case "]": model.want(speed: model.wanted.speed + 5)
    case "1", "2", "3", "4", "5", "6", "7", "8", "9": model.jump(Int(key)! - 1)
    case "=", "+": model.zoom(by: 2)
    case "-": model.zoom(by: 0.5)
    case "0": model.zoomToFit()
    case "g": model.gridOn.toggle()
    default: return false
    }
    return true
}

@MainActor
func chooseSong(_ model: AppModel) {
    let panel = NSOpenPanel()
    panel.allowedContentTypes = [.audio]
    panel.allowsMultipleSelection = false
    if panel.runModal() == .OK, let url = panel.url { model.split(url) }
}
