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
        // Songsterr or Ultimate Guitar, searched for the open song, beside the mixer.
        WindowGroup("Tab", id: "web", for: URL.self) { $url in
            if let url { WebTabWindow(start: url) }
        }
        .defaultSize(width: 1000, height: 820)
    }

    /// Single-key shortcuts, except while someone is typing a name.
    private func listenForKeys() {
        guard keys == nil else { return }
        let model = self.model
        keys = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            let handled = MainActor.assumeIsolated { !showsWebPage(event.window) && handleKey(event, model) }
            return handled ? nil : event
        }
        // A sideways swipe moves a zoomed-in view along the song; up and down still scroll the page.
        swipes = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel) { event in
            let handled = MainActor.assumeIsolated { () -> Bool in
                guard model.screen == .mixer, model.zoom > 1, !showsWebPage(event.window),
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
    // Esc leaves a new tempo, even from one of its number fields (which would otherwise keep Esc to themselves):
    // the bars, grid and click go back, and the cursor leaves the field. The cursor first: a field hands over
    // its text as it is left, which would start the new tempo again; the new tempo goes after that.
    if event.keyCode == 53, model.screen == .mixer, model.tempoPoint != nil {
        NSApp.keyWindow?.makeFirstResponder(nil)
        DispatchQueue.main.async { model.removeTempoPoint() }
        return true
    }
    if model.screen == .mixer, !model.preview, !(NSApp.keyWindow?.firstResponder is NSTextView), handleTabKey(event, model) {
        return true
    }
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

/// Editing a tab: with a place selected, digits write the fret there, Delete removes the note,
/// the arrows move along the song and across the strings, and Esc lets go. ⌘Z undoes.
@MainActor
private func handleTabKey(_ event: NSEvent, _ model: AppModel) -> Bool {
    let mods = event.modifierFlags.intersection([.command, .control, .option, .shift])
    if mods == .command, event.charactersIgnoringModifiers?.lowercased() == "z" {
        model.undoTab()
        return true
    }
    guard model.tabPick != nil, mods.subtracting(.shift).isEmpty else { return false }
    switch event.keyCode {
    case 53: model.pickTab(nil) // Esc
    case 51, 117: model.removeTabNote() // Delete, forward delete
    case 123: model.moveTabPick(slots: mods.contains(.shift) ? -4 : -1, strings: 0) // left; with Shift a beat
    case 124: model.moveTabPick(slots: mods.contains(.shift) ? 4 : 1, strings: 0)
    case 126: model.moveTabPick(slots: 0, strings: 1) // up: the next higher string
    case 125: model.moveTabPick(slots: 0, strings: -1)
    default:
        guard !event.isARepeat, let key = event.charactersIgnoringModifiers, key.count == 1,
              let digit = Int(key), mods.isEmpty else { return false }
        model.typeFret(digit)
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
