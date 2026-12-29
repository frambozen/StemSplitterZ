import AppKit
import AVFoundation
import SwiftUI
import UniformTypeIdentifiers

/// Changes many times a second, so only the playhead and the time watch it.
final class Playhead: ObservableObject {
    @Published var time = 0.0
}

/// Changes on each beat, so the chord chart and lights watch this instead.
final class Pulse: ObservableObject {
    @Published var playing = false
    @Published var beat = -1
    @Published var chord = -1
    @Published var cue = -1
    @Published var count = 0
    @Published var waiting = false
}

/// Reports when a recorder has finished writing its file, which can be after stop() returns.
private final class TakeDone: NSObject, AVAudioRecorderDelegate {
    var finished: (Bool) -> Void = { _ in }

    func audioRecorderDidFinishRecording(_ recorder: AVAudioRecorder, successfully flag: Bool) {
        let finished = self.finished
        DispatchQueue.main.async { finished(flag) }
    }

    func audioRecorderEncodeErrorDidOccur(_ recorder: AVAudioRecorder, error: Error?) {
        let finished = self.finished
        DispatchQueue.main.async { finished(false) }
    }
}

@MainActor
final class AppModel: ObservableObject {
    enum Screen { case starting, setup, start, splitting, mixer }

    /// Sections begin just before their first hit, as in engine.c.
    static let edge = 0.01

    let playhead = Playhead()
    let pulse = Pulse()
    private let helper = Helper()
    private let player = Player()

    @Published var screen = Screen.starting
    @Published var lang = Locale.preferredLanguages.first?.hasPrefix("en") == true ? "en" : "id"
    @Published var hello: Hello?
    @Published var songs: [SongItem] = []
    /// "htdemucs_6s" (standard) or "bs-roformer-sw" (high quality), for the next split.
    @Published var splitModel = "htdemucs_6s"
    /// Split the kick off the drums after each song.
    @Published var kickOn = false
    /// Split the lead off the guitar after each song.
    @Published var leadOn = false
    @Published var splittingKick = false
    @Published var problem: String?
    @Published var note = ""

    @Published var job: Job?
    @Published var jobName = ""
    /// The mixer shows a song that is still being split.
    @Published var preview = false
    @Published var readyCells: [Bool] = []
    @Published var cellSeconds = 10.0

    @Published var song: Song? {
        didSet {
            // A tone clip or a new tempo not yet set belongs to the song it was made on, however another one comes in.
            if song?.song != oldValue?.song {
                previewingClip = false
                loopBeforeClip = nil
                clip = nil
                tempoPoint = nil
            }
        }
    }
    @Published var wave: Wave?
    @Published var line = Line()
    /// How many times closer than the whole song the tracks are, and where they start.
    @Published var zoom = 1.0
    @Published var viewStart = 0.0
    @Published var gridOn = true
    @Published var sidebarOn = true
    /// Which guitar the Guitar track plays: "both", "lead" or "rhythm".
    @Published var splittingGuitar = false
    /// How the next guitar split is made: "model" (the lead guitar model) or "stereo" (by the mix).
    @Published var guitarBy = "model"
    /// The cue whose voice is being recorded.
    @Published var recordingCue: Int?
    @Published var practice = Practice()
    @Published var wanted = Practice()
    @Published var loop: ClosedRange<Double>?
    @Published var busy = false

    @Published var levels: [Source: Double] = [.click: 0.8]
    @Published var muted: Set<Source> = []
    @Published var soloed: Set<Source> = []
    @Published var clickOn = false
    @Published var voiceOn = false
    @Published var countIn = false

    @Published var devices: [Device] = []
    @Published var deviceChoice = ""
    @Published var outputs = 0
    @Published var routes: [String: [Int]] = [:]

    private var files: [String] = []
    private var family = 0
    private var opened: URL?
    private var voices: [String: String] = [:]
    private var practiceTask: Task<Void, Never>?
    private var testTask: Task<Void, Never>?
    private var recorder: AVAudioRecorder?
    private var take: URL?
    private let takeDone = TakeDone()
    private var hearing: NSSound?
    private var taps: [Date] = []
    private var tapTask: Task<Void, Never>?
    private var timer: Timer?
    private var openDevice: Device?
    private var seenChanges = -1
    private var awake: NSObjectProtocol?

    /// Indonesian and English side by side, so neither can be forgotten.
    func t(_ indonesian: String, _ english: String) -> String { lang == "id" ? indonesian : english }

    // MARK: - Starting

    func begin() {
        guard screen == .starting else { return }
        guard FileManager.default.isExecutableFile(atPath: Helper.python.path) else {
            screen = .setup
            return
        }
        Task {
            do {
                try helper.start()
                let hello: Hello = try await helper.ask("hello")
                self.hello = hello
                lang = hello.settings.lang ?? lang
                routes = hello.settings.routes
                deviceChoice = hello.settings.device
                splitModel = hello.settings.model ?? splitModel
                kickOn = hello.settings.kick ?? false
                leadOn = hello.settings.lead ?? false
                songs = try await helper.ask("songs")
                screen = .start
                if let opened { split(opened) }
            } catch {
                problem = message(error)
                screen = .setup
            }
        }
        for source in Source.allCases { applyRoute(source) }
        applyLevels()
        checkDevices()
        let timer = Timer(timeInterval: 1 / 30, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.tick() }
        }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    func quit() {
        player.pause()
        helper.stop()
    }

    func setLanguage(_ new: String) {
        lang = new
        saveSettings(["lang": new])
        loadVoices()
    }

    private func saveSettings(_ change: [String: Any]) {
        Task {
            do { let _: Settings = try await helper.ask("save_settings", ["change": change]) }
            catch { problem = message(error) }
        }
    }

    // MARK: - Splitting

    func split(_ url: URL) {
        if screen == .starting { // opened by dropping a song on the Dock icon
            opened = url
            return
        }
        guard screen == .start || screen == .mixer, job == nil else { return }
        player.pause()
        problem = nil
        jobName = url.deletingPathExtension().lastPathComponent
        screen = .splitting
        Task {
            do {
                var job: Job = try await helper.ask("split", ["path": url.path])
                self.job = job
                while job.running {
                    if let preview = job.preview, preview.ready.contains(true) { listen(preview) }
                    try await Task.sleep(nanoseconds: 300_000_000)
                    job = try await helper.ask("job", ["id": job.id])
                    self.job = job
                }
                if let error = job.error { throw Helper.Failure(code: error) }
                if let name = job.song {
                    if preview { try await finish(name) } else { try await show(name) }
                } else {
                    leavePreview()
                }
                songs = try await helper.ask("songs")
            } catch {
                problem = message(error)
                leavePreview()
            }
            self.job = nil
        }
    }

    func splitURL(_ urlString: String) {
        guard screen == .start || screen == .mixer, job == nil else { return }
        let trimmed = urlString.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        player.pause()
        problem = nil
        jobName = "URL"
        screen = .splitting
        Task {
            do {
                var job: Job = try await helper.ask("split_url", ["url": trimmed])
                jobName = job.name   // use the title yt-dlp found
                self.job = job
                while job.running {
                    if let preview = job.preview, preview.ready.contains(true) { listen(preview) }
                    try await Task.sleep(nanoseconds: 300_000_000)
                    job = try await helper.ask("job", ["id": job.id])
                    self.job = job
                }
                if let error = job.error { throw Helper.Failure(code: error) }
                if let name = job.song {
                    if preview { try await finish(name) } else { try await show(name) }
                } else {
                    leavePreview()
                }
                songs = try await helper.ask("songs")
            } catch {
                problem = message(error)
                leavePreview()
            }
            self.job = nil
        }
    }

    /// Shows the mixer as soon as the first part is split, and follows along after that.
    private func listen(_ new: Preview) {
        readyCells = new.ready
        cellSeconds = new.cell
        player.ready(new.ready, cell: new.cell)
        if preview {
            song?.peaks = new.peaks
        } else if screen == .splitting {
            family += 1
            song = Song(song: jobName, folder: "", seconds: new.seconds, peaks: new.peaks)
            wave = nil
            zoomToFit()
            line = Line()
            files = new.files + ["", ""] // the stream plays the whole kit and guitar; no kick or lead yet
            practice = Practice()
            wanted = Practice()
            loop = nil
            resetMixer()
            player.seek(0)
            guard rebuild() else { return } // not readable yet: stay on the progress screen
            preview = true
            screen = .mixer
        }
        let done = Int((job?.progress ?? 0) * 100)
        note = t("Bagian lain masih dipisahkan… \(done)%. Ketukan, akor, tempo, dan nada menyusul.",
                 "Still splitting the rest… \(done)%. Beats, chords, speed and key come after.")
    }

    /// The finished stems take over where the preview is, without a gap.
    private func finish(_ name: String) async throws {
        let song: Song = try await helper.ask("song", ["song": name])
        let line: Line = try await helper.ask("view", ["song": name])
        let ready: PracticeReply = try await helper.ask("practice", ["song": name, "speed": 100, "key": 0])
        self.song = song
        self.line = line
        files = ready.files
        preview = false
        readyCells = []
        rebuild()
        player.ready([], cell: cellSeconds)
        note = t("Selesai. Stem-stemnya ada di ", "Finished. The stems are in ") + song.folder
        loadVoices()
        loadWave(name)
        loadTabs(name)
        watchKick(name)
        watchLead(name)
        if let fresh: Hello = try? await helper.ask("hello") { hello = fresh } // a model may be downloaded now
    }

    private func leavePreview() {
        guard preview || screen == .splitting else { return }
        player.pause()
        player.ready([], cell: cellSeconds)
        preview = false
        readyCells = []
        song = nil
        screen = .start
    }

    private func resetMixer() {
        muted = []
        soloed = []
        levels = [.click: 0.8]
        clickOn = false
        voiceOn = false
        countIn = false
        applyLevels()
    }

    func cancelSplit() {
        guard let job else { return }
        Task { let _: Bool? = try? await helper.ask("cancel", ["id": job.id]) }
    }

    func goHome() {
        guard screen == .mixer, !preview else { return }
        flushTab()
        player.pause()
        problem = nil
        screen = .start
        Task { songs = (try? await helper.ask("songs")) ?? songs }
    }

    func open(_ name: String) {
        problem = nil
        Task {
            do { try await show(name) } catch { problem = message(error) }
        }
    }

    private func show(_ name: String) async throws {
        busy = true
        defer { busy = false }
        let song: Song = try await helper.ask("song", ["song": name])
        let line: Line = try await helper.ask("view", ["song": name])
        let ready: PracticeReply = try await helper.ask("practice", ["song": name, "speed": 100, "key": 0])
        flushTab()
        player.pause()
        practiceTask?.cancel()
        family += 1 // its own, so the kick, once split off, can take over with no gap
        self.song = song
        self.line = line
        wave = nil
        zoomToFit()
        files = ready.files
        practice = Practice()
        wanted = Practice()
        loop = nil
        resetMixer()
        player.seek(0)
        rebuild()
        note = t("Stem-stemnya ada di ", "The stems are in ") + song.folder
        screen = .mixer
        loadVoices()
        loadWave(name)
        loadTabs(name)
        watchKick(name)
        watchLead(name)
        // A name field must not swallow the space bar when the window appears.
        try? await Task.sleep(nanoseconds: 200_000_000)
        NSApp.keyWindow?.makeFirstResponder(nil)
    }

    // MARK: - Playing

    @discardableResult
    private func rebuild() -> Bool {
        guard song != nil, files.count == 8 else { return false }
        let spoken = line.cues.compactMap { cue in voices[voiceKey(cue)].map { (cue.t, $0) } }
        if !player.use(files: files, speed: practice.speed, line: shownLine, voices: spoken, loop: loop, family: family) {
            if !preview && screen != .splitting { problem = message(Helper.Failure(code: "not_found")) }
            return false
        }
        return true
    }

    private func tick() {
        if Player.deviceChanges != seenChanges { checkDevices() }
        let time = player.position
        if playhead.time != time { playhead.time = time }
        let playing = player.playing
        if playing { reveal(time) }
        if pulse.playing != playing {
            pulse.playing = playing
            keepAwake(playing)
        }
        let now = time + AppModel.edge + 0.002
        update(\.beat, lowerBound(line.beats, now) - 1)
        update(\.chord, (line.chords.lastIndex { $0.t <= now }) ?? -1)
        update(\.cue, (line.cues.lastIndex { $0.t <= now }) ?? -1)
        update(\.count, player.count)
        let waiting = player.waiting
        if pulse.waiting != waiting { pulse.waiting = waiting }
    }

    private func update(_ path: ReferenceWritableKeyPath<Pulse, Int>, _ value: Int) {
        if pulse[keyPath: path] != value { pulse[keyPath: path] = value }
    }

    /// The Mac must not doze off in the middle of a song.
    private func keepAwake(_ on: Bool) {
        if on, awake == nil {
            awake = ProcessInfo.processInfo.beginActivity(options: [.userInitiated, .idleDisplaySleepDisabled],
                                                          reason: "Playing a song")
        } else if !on, let token = awake {
            ProcessInfo.processInfo.endActivity(token)
            awake = nil
        }
    }

    func togglePlay() {
        guard screen == .mixer else { return }
        if previewingClip { return stopClipPreview() }
        if player.playing {
            player.pause()
        } else if outputs == 0 {
            problem = t("Tidak ada output audio yang bisa dibuka.", "No audio output could be opened.")
        } else {
            player.play(countIn: countIn)
        }
    }

    func seek(_ time: Double) {
        guard let song else { return }
        let time = min(max(0, time), song.seconds)
        player.seek(time)
        reveal(time)
        if preview, let job { // split that part next
            Task { let _: Bool? = try? await helper.ask("focus", ["id": job.id, "seconds": time]) }
        }
    }

    func seek(beat: Int) {
        if line.beats.indices.contains(beat) { seek(line.beats[beat] - AppModel.edge) }
    }

    // MARK: - Zoom

    var window: TimeWindow {
        let seconds = max(song?.seconds ?? 1, 0.1)
        return TimeWindow(start: viewStart, span: seconds / zoom)
    }

    /// At most four seconds across the tracks.
    var maxZoom: Double { max(1, (song?.seconds ?? 1) / 4) }

    /// Zooms so that `time` (the playhead unless given) stays where it is on screen.
    func zoom(to level: Double, around time: Double? = nil) {
        guard let song else { return }
        let old = window
        let anchor = time ?? playhead.time
        let place = (anchor - old.start) / old.span
        zoom = min(max(1, level), maxZoom)
        let span = max(song.seconds, 0.1) / zoom
        pan(to: anchor - ((0...1).contains(place) ? place : 0.5) * span)
    }

    func zoom(by factor: Double) { zoom(to: zoom * factor) }

    func zoomToFit() {
        zoom = 1
        viewStart = 0
    }

    func pan(to start: Double) {
        let seconds = max(song?.seconds ?? 1, 0.1)
        let new = min(max(0, start), max(0, seconds - seconds / zoom))
        if viewStart != new { viewStart = new }
    }

    /// Pages the tracks along so `time` stays in view.
    private func reveal(_ time: Double) {
        guard zoom > 1 else { return }
        let shown = window
        if time < shown.start || time > shown.start + shown.span * 0.92 { pan(to: time - shown.span * 0.08) }
    }

    private func loadWave(_ name: String) {
        Task {
            let wave: Wave? = try? await helper.ask("wave", ["song": name])
            if song?.song == name, let wave { self.wave = wave }
        }
    }

    // MARK: - Mixer

    func applyLevels() {
        // A tone clip is heard as it will be saved: its stem alone, at full level, with no click or cues.
        let clipAlone = previewingClip ? clip?.stem : nil
        for source in Source.allCases {
            let on: Bool
            switch source {
            case .click: on = clickOn && clipAlone == nil
            case .cue: on = voiceOn && clipAlone == nil
            default:
                if let clipAlone { on = source == clipAlone }
                else { on = soloed.isEmpty ? !muted.contains(source) : soloed.contains(source) }
            }
            player.set(source, level: source == clipAlone ? 1 : levels[source] ?? 1, on: on)
        }
    }

    func isHeard(_ source: Source) -> Bool {
        soloed.isEmpty ? !muted.contains(source) : soloed.contains(source)
    }

    func toggleMute(_ source: Source) {
        muted.formSymmetricDifference([source])
        applyLevels()
    }

    func toggleSolo(_ source: Source) {
        soloed.formSymmetricDifference([source])
        applyLevels()
    }

    func toggleClick() {
        guard !preview else { return }
        clickOn.toggle()
        applyLevels()
    }

    func toggleVoice() {
        guard !preview else { return }
        voiceOn.toggle()
        applyLevels()
    }

    func setLevel(_ source: Source, _ value: Double) {
        levels[source] = value
        applyLevels()
    }

    func saveMix() {
        guard let song, !preview else { return }
        note = t("Menyimpan mix…", "Saving the mix…")
        let gains = Source.stems.map { isHeard($0) ? levels[$0] ?? 1 : 0 }
        let params: [String: Any] = [
            "song": song.song, "gains": gains, "click": clickOn ? levels[.click] ?? 1 : 0,
            "cue": voiceOn ? levels[.cue] ?? 1 : 0, "speed": practice.speed, "key": practice.key,
            "routes": routes, "lang": lang,
        ]
        Task {
            do {
                let file: String = try await helper.ask("save_mix", params)
                note = t("Tersimpan: ", "Saved: ") + file
            } catch {
                note = message(error)
            }
        }
    }

    func reveal() {
        if let song { NSWorkspace.shared.open(URL(fileURLWithPath: song.folder)) }
    }

    // MARK: - Speed and key

    func want(speed: Int? = nil, key: Int? = nil) {
        guard !preview else { return }
        wanted.speed = min(max(speed ?? wanted.speed, 50), 125)
        wanted.key = min(max(key ?? wanted.key, -6), 6)
        practiceTask?.cancel()
        practiceTask = Task { await prepare(wanted) }
    }

    /// The old version keeps playing until the new one is ready.
    private func prepare(_ goal: Practice) async {
        guard let song else { return }
        do {
            try await Task.sleep(nanoseconds: 450_000_000)
            while true {
                let reply: PracticeReply = try await helper.ask(
                    "practice", ["song": song.song, "speed": goal.speed, "key": goal.key])
                try Task.checkCancellation()
                if reply.state == "failed" { throw Helper.Failure(code: "practice") }
                if reply.state == "ready" {
                    let view: Line = try await helper.ask("view", ["song": song.song, "key": goal.key])
                    try Task.checkCancellation()
                    files = reply.files
                    family += 1 // other audio: a short crossfade, not a cut
                    practice = goal
                    line = view
                    rebuild()
                    note = t("Tempo dan nada siap.", "The new speed and key are ready.")
                    return
                }
                note = t("Menyiapkan tempo dan nada… ", "Preparing the new speed and key… ")
                    + "\(Int(reply.progress * 100))%"
                try await Task.sleep(nanoseconds: 300_000_000)
            }
        } catch {
            if error is CancellationError || Task.isCancelled { return }
            wanted = practice
            note = message(error)
        }
    }

    // MARK: - Beats, chords and cues

    func edit(_ action: String, _ params: [String: Any] = [:]) {
        guard let song, !preview else { return }
        let slow = action.hasPrefix("detect")
        if slow {
            busy = true
            note = t("Menganalisis lagu…", "Listening to the song…")
        }
        var all = params
        all["song"] = song.song
        all["action"] = action
        all["key"] = practice.key
        all["at"] = player.position
        Task {
            do {
                let new: Line = try await helper.ask("edit", all)
                guard self.song?.song == song.song else { return }
                line = new
                if loop != nil { loop = section(at: player.position) }
                rebuild()
                loadVoices()
                if slow { note = new.beats.isEmpty ? t("Ketukan tidak ditemukan. Coba Ketuk tempo.", "No beat found. Try Tap tempo.") : "" }
            } catch {
                note = message(error)
            }
            if slow { busy = false }
        }
    }

    func addCue() { edit("add_cue", ["word": t("Bagian", "Section")]) }

    // MARK: - Tabs

    /// The note model for tabs, when this Mac can run it.
    var noteModel: ModelOption? { hello?.models.first { $0.id == "notes" && $0.available } }

    /// The open song's tabs, by stem.
    @Published var tabs: [String: Tab] = [:]
    /// The stem whose tab is shown.
    @Published var tabStem = "lead"
    /// The tuning for a stem with no tab yet.
    @Published var tabTuning: [String: String] = [:]
    /// A tab being transcribed for the open song.
    @Published var tabJob: TabJob?
    /// The selected place, where typing a fret puts a note.
    @Published var tabPick: TabPlace?
    private var tabTyped: (place: TabPlace, at: Date)?
    private var tabHistory: [(stem: String, tab: Tab?)] = []
    private var tabSave: Task<Void, Never>?

    static let guitarTunings = ["standard", "half_down", "drop_d"]
    static let bassTunings = ["bass", "bass_half_down"]

    /// The stems a tab can be made from in this song: the lead once it is apart (the whole guitar until then)
    /// and the bass. A rhythm part is mostly chords, which a one-note-at-a-time tab cannot write, so it has none.
    var tabStems: [String] { [song?.lead == true ? "lead" : "guitar", "bass"] }

    func tabTuningName(_ name: String) -> String {
        switch name {
        case "standard": return t("Standar (E A D G B E)", "Standard (E A D G B E)")
        case "half_down": return t("Turun setengah (E♭ A♭ D♭ G♭ B♭ E♭)", "Half step down (E♭ A♭ D♭ G♭ B♭ E♭)")
        case "drop_d": return "Drop D (D A D G B E)"
        case "bass": return t("Bas standar (E A D G)", "Standard bass (E A D G)")
        case "bass_half_down": return t("Bas turun setengah (E♭ A♭ D♭ G♭)", "Bass, half step down (E♭ A♭ D♭ G♭)")
        default: return name
        }
    }

    /// The shown stem's tuning: its tab's, or the one chosen for its next transcription.
    var shownTuning: String {
        tabs[tabStem]?.tuningName ?? tabTuning[tabStem] ?? (tabStem == "bass" ? "bass" : "standard")
    }

    private static let tuningNotes = ["standard": [40, 45, 50, 55, 59, 64], "half_down": [39, 44, 49, 54, 58, 63],
                                      "drop_d": [38, 45, 50, 55, 59, 64], "bass": [28, 33, 38, 43], "bass_half_down": [27, 32, 37, 42]]

    /// The shown tab, or an empty one to write in by hand.
    var shownTab: Tab {
        tabs[tabStem] ?? Tab(tuningName: shownTuning, tuning: AppModel.tuningNotes[shownTuning] ?? [], notes: [])
    }

    private func loadTabs(_ name: String) {
        tabs = [:]
        tabPick = nil
        tabHistory = []
        if !tabStems.contains(tabStem) { tabStem = tabStems[0] }
        Task {
            guard let found: Tabs = try? await helper.ask("tabs", ["song": name]), song?.song == name else { return }
            tabs = found.tabs
            if tabs[tabStem] == nil, let made = tabStems.first(where: { tabs[$0] != nil }) { tabStem = made }
            watchTab(name)
        }
    }

    func showTab(_ stem: String) {
        tabStem = stem
        tabPick = nil
    }

    /// Makes a draft tab of the shown stem; it replaces what is there.
    func transcribe() {
        guard let song, !preview, tabJob == nil else { return }
        let stem = tabStem
        Task {
            do {
                let _: TabJob = try await helper.ask("transcribe", ["song": song.song, "stem": stem, "tuning": shownTuning])
                watchTab(song.song, started: true)
            } catch let failure as Helper.Failure where failure.code == "empty" {
                problem = t("Stem ini kosong, jadi tidak ada nada yang bisa ditulis.", "This stem is silent, so there are no notes to write down.")
            } catch let failure as Helper.Failure where failure.code == "not_found" {
                problem = t("Stem ini belum ada di lagu ini.", "This song has no such stem yet.")
            } catch {
                problem = message(error)
            }
        }
    }

    /// Follows a tab being transcribed, and shows it when it is done. `started`: just asked for, so a
    /// transcription already finished by the first look (a short song) is shown too.
    private func watchTab(_ name: String, started: Bool = false) {
        Task {
            guard var job: TabJob = try? await helper.ask("tab_status", ["song": name]),
                  job.state == "working" || (started && job.state != "none") else { return }
            while job.state == "working" {
                guard song?.song == name else { return }
                tabJob = job
                try? await Task.sleep(nanoseconds: 300_000_000)
                guard let next: TabJob = try? await helper.ask("tab_status", ["song": name]) else { break }
                job = next
            }
            tabJob = nil
            guard song?.song == name else { return }
            if job.state == "failed" {
                problem = message(Helper.Failure(code: job.error ?? "internal"))
                return
            }
            if let found: Tabs = try? await helper.ask("tabs", ["song": name]), song?.song == name {
                if let stem = job.stem { remember(stem) }
                tabs = found.tabs
                if let stem = job.stem { tabStem = stem }
                if hello != nil, let fresh: Hello = try? await helper.ask("hello") { hello = fresh }
            }
        }
    }

    /// The same notes in another tuning, each given a string and fret again; with no tab yet, the tuning for the next.
    func chooseTuning(_ name: String) {
        guard let song, name != shownTuning else { return }
        guard tabs[tabStem] != nil else {
            tabTuning[tabStem] = name
            return
        }
        let stem = tabStem
        flushTab()
        Task {
            do {
                let tab: Tab = try await helper.ask("retune_tab", ["song": song.song, "stem": stem, "tuning": name])
                guard self.song?.song == song.song else { return }
                remember(stem)
                tabs[stem] = tab
                tabPick = nil
            } catch {
                problem = message(error)
            }
        }
    }

    func slot(of note: TabNote) -> Int { Int((beatPlace(note.t, line.beats) * 4).rounded()) }

    private func time(ofSlot slot: Int) -> Double { beatTime(Double(slot) / 4, line.beats) }

    /// The note at a place, if there is one.
    func tabNote(at place: TabPlace) -> Int? {
        shownTab.notes.firstIndex { $0.string == place.string && slot(of: $0) == place.slot }
    }

    func pickTab(_ place: TabPlace?) {
        tabPick = place
        tabTyped = nil
    }

    /// A digit typed at the selected place: the fret there. Two digits typed quickly make 10-24.
    func typeFret(_ digit: Int) {
        guard let place = tabPick else { return }
        var fret = digit
        if let typed = tabTyped, typed.place == place, Date().timeIntervalSince(typed.at) < 1,
           let index = tabNote(at: place), shownTab.notes[index].fret * 10 + digit <= 24 {
            fret = shownTab.notes[index].fret * 10 + digit
        }
        tabTyped = (place, Date())
        changeTab { tab in
            if let index = tab.notes.firstIndex(where: { $0.string == place.string && self.slot(of: $0) == place.slot }) {
                tab.notes[index].fret = fret
            } else {
                tab.notes.append(TabNote(t: self.time(ofSlot: place.slot), string: place.string, fret: fret))
                tab.notes.sort { ($0.t, $0.string) < ($1.t, $1.string) }
            }
        }
    }

    func removeTabNote() {
        guard let place = tabPick, tabNote(at: place) != nil else { return }
        tabTyped = nil
        changeTab { tab in tab.notes.removeAll { $0.string == place.string && self.slot(of: $0) == place.slot } }
    }

    /// Moves the selection by 16ths and strings (up is the next higher string).
    func moveTabPick(slots: Int, strings: Int) {
        guard var place = tabPick else { return }
        place.slot += slots
        place.string = min(max(0, place.string + strings), shownTab.tuning.count - 1)
        pickTab(place)
        if !pulse.playing { seek(time(ofSlot: place.slot) - AppModel.edge) } // the page, and Space, follow
    }

    func undoTab() {
        guard let last = tabHistory.popLast(), song != nil else { return }
        tabStem = last.stem
        tabPick = nil
        if let tab = last.tab {
            tabs[last.stem] = tab
            saveTab(last.stem)
        } else { // there was no tab before: none again
            tabs[last.stem] = nil
            removeTab(last.stem)
        }
    }

    /// Deletes the shown stem's tab (⌘Z brings it back). The section is a slim bar again.
    func deleteTab() {
        guard tabs[tabStem] != nil else { return }
        let stem = tabStem
        remember(stem)
        tabs[stem] = nil
        tabPick = nil
        removeTab(stem)
    }

    private func removeTab(_ stem: String) {
        guard let name = song?.song else { return }
        tabSave?.cancel()
        tabSave = nil
        Task {
            do { let _: Tabs = try await helper.ask("delete_tab", ["song": name, "stem": stem]) }
            catch { problem = message(error) }
        }
    }

    private func remember(_ stem: String) {
        tabHistory.append((stem, tabs[stem]))
        if tabHistory.count > 100 { tabHistory.removeFirst() }
    }

    private func changeTab(_ change: (inout Tab) -> Void) {
        let stem = tabStem
        var tab = shownTab
        remember(stem)
        change(&tab)
        tabs[stem] = tab
        saveTab(stem)
    }

    /// Saved shortly after the last change, so typing two digits is one save.
    private func saveTab(_ stem: String) {
        guard let name = song?.song else { return }
        tabSave?.cancel()
        tabSave = Task {
            try? await Task.sleep(nanoseconds: 500_000_000)
            guard !Task.isCancelled else { return }
            await writeTab(name, stem)
        }
    }

    private func flushTab() {
        guard let task = tabSave else { return }
        task.cancel()
        tabSave = nil
        guard let name = song?.song else { return }
        let stems = Array(tabs.keys)
        Task { for stem in stems { await writeTab(name, stem) } }
    }

    private func writeTab(_ name: String, _ stem: String) async {
        guard let tab = tabs[stem] else { return }
        let payload: [String: Any] = ["tuning_name": tab.tuningName,
                                      "notes": tab.notes.map { ["t": $0.t, "string": $0.string, "fret": $0.fret] }]
        do {
            let _: Tab = try await helper.ask("save_tab", ["song": name, "stem": stem, "tab": payload])
        } catch {
            problem = message(error)
        }
    }

    // MARK: - Guitar lead and rhythm

    /// The lead guitar model, when this Mac can run it.
    var leadModel: ModelOption? { hello?.models.first { $0.id == "lead-rhythm" && $0.available } }

    /// How far the lead split of the open song is, while it runs.
    @Published var leadProgress: (stage: String, progress: Double)?

    /// The Lead guitar track shows once the song has a lead, while one is split off, and,
    /// with the setting on, from the start, empty.
    var showsLead: Bool {
        song?.lead == true || splittingGuitar || song?.planned.contains("lead") == true || (preview && leadOn && leadModel != nil)
    }

    /// What the empty Lead guitar track says until the lead is apart.
    var leadWaiting: String {
        if preview { return t("Gitar melodi dipisahkan setelah lagu selesai dipisahkan.", "The lead is split off after the song is split.") }
        guard let now = leadProgress else { return t("Gitar melodi masih di dalam Gitar.", "The lead is still in the guitar.") }
        return (now.stage == "fetching" ? t("Mengunduh model gitar melodi/ritem (sekali saja)… ", "Downloading the lead/rhythm model (only once)… ")
                                        : t("Memisahkan gitar melodi dan ritem… ", "Splitting the guitar into lead and rhythm… "))
            + "\(Int(now.progress * 100))%"
    }

    func choose(lead on: Bool) {
        leadOn = on
        saveSettings(["lead": on])
    }

    /// Splits the guitar stem into lead and rhythm the way `guitarBy` says: first time, or again.
    func splitGuitar() {
        guard let song, !preview, !splittingGuitar else { return }
        let by = leadModel == nil ? "stereo" : guitarBy
        Task {
            do {
                let _: GuitarJob = try await helper.ask("split_guitar", ["song": song.song, "by": by])
                watchLead(song.song, again: song.lead)
            } catch let failure as Helper.Failure where failure.code == "empty" {
                problem = t("Stem gitar lagu ini kosong, jadi tidak ada yang bisa dipisahkan.",
                            "This song's guitar stem is silent, so there is nothing to split.")
            } catch {
                problem = message(error)
            }
        }
    }

    /// Follows the lead being split off this song's guitar, and takes it in when it is ready.
    /// `again`: the song had a lead already, and is being split anew.
    private func watchLead(_ name: String, again: Bool = false) {
        guard again || song?.lead == false else { return }
        Task {
            var job: GuitarJob
            do { job = try await helper.ask("guitar_status", ["song": name]) } catch { return }
            // Chosen when the song was split, but cut short (the app quit): it starts again now.
            if !again && job.state != "working" && job.state != "done" && song?.planned.contains("lead") == true
                && leadModel != nil && song?.lead == false {
                guard let started: GuitarJob = try? await helper.ask("split_guitar", ["song": name, "by": "model"]) else { return }
                job = started
            }
            if job.state == "done" && !again { return await adoptLead(name, again: false) } // finished while closed
            guard job.state == "working" else { return }
            splittingGuitar = true
            defer {
                splittingGuitar = false
                leadProgress = nil
            }
            while job.state == "working" {
                guard song?.song == name else { return }
                leadProgress = (job.stage, job.progress)
                note = leadWaiting
                try? await Task.sleep(nanoseconds: 400_000_000)
                guard let next: GuitarJob = try? await helper.ask("guitar_status", ["song": name]) else { return }
                job = next
            }
            guard song?.song == name else { return }
            if job.state == "failed" {
                note = message(Helper.Failure(code: job.error ?? "internal"))
                return
            }
            await adoptLead(name, again: again)
        }
    }

    /// The song now has the lead as a stem of its own, and the guitar is the rhythm. The first time,
    /// the lead inherits the guitar's level, mute, solo and output, and takes over with no gap.
    private func adoptLead(_ name: String, again: Bool) async {
        guard let fresh: Song = try? await helper.ask("song", ["song": name]), fresh.lead,
              let ready: PracticeReply = try? await helper.ask(
                "practice", ["song": name, "speed": practice.speed, "key": practice.key]),
              song?.song == name else { return }
        if !again {
            levels[.lead] = levels[.guitar] ?? 1
            if muted.contains(.guitar) { muted.insert(.lead) }
            if soloed.contains(.guitar) { soloed.insert(.lead) }
            if routes[Source.lead.code] == nil, let guitar = routes[Source.guitar.code] {
                var new = routes
                new[Source.lead.code] = guitar
                setRoutes(new)
            }
            applyLevels()
            applyRoute(.lead)
        }
        song?.lead = true
        if tabStem == "guitar" { showTab("lead") } // the guitar is the rhythm now, which has no tab
        song?.guitarSplit = fresh.guitarSplit
        song?.peaks = fresh.peaks
        wave = nil
        loadWave(name)
        if let fresher: Hello = try? await helper.ask("hello") { hello = fresher } // the model may be downloaded now
        if let found = fresh.guitarSplit, !found.suitable {
            note = guitarWarning(found)
        } else {
            note = t("Gitar melodi dan ritem kini terpisah.", "Lead and rhythm guitar are now apart.")
        }
        if again { family += 1 } // other audio after a new split: a short crossfade, not a cut
        if ready.state == "ready" {
            files = ready.files
            rebuild() // the first time, the same family: lead + rhythm take over with no gap
        } else {
            practiceTask?.cancel()
            practiceTask = Task { await prepare(practice) } // another speed or key: rendered first
        }
    }

    /// Lead and rhythm back into one guitar track, as it was split from the song.
    func mergeGuitar() {
        guard let song, song.lead, !preview, !splittingGuitar else { return }
        let name = song.song
        Task {
            do {
                let _: Merged = try await helper.ask("merge_guitar", ["song": name])
                let fresh: Song = try await helper.ask("song", ["song": name])
                let ready: PracticeReply = try await helper.ask(
                    "practice", ["song": name, "speed": practice.speed, "key": practice.key])
                guard self.song?.song == name else { return }
                self.song?.lead = false
                if tabStem == "lead" { showTab("guitar") }
                self.song?.guitarSplit = nil
                self.song?.planned = fresh.planned
                self.song?.peaks = fresh.peaks
                muted.remove(.lead)
                soloed.remove(.lead)
                applyLevels()
                wave = nil
                loadWave(name)
                note = t("Gitar melodi dan ritem digabung kembali menjadi satu Gitar.", "Lead and rhythm are one guitar again.")
                family += 1 // other audio: a short crossfade, not a cut
                if ready.state == "ready" {
                    files = ready.files
                    rebuild()
                } else {
                    practiceTask?.cancel()
                    practiceTask = Task { await prepare(practice) }
                }
            } catch {
                problem = message(error)
            }
        }
    }

    /// Why a lead/rhythm split is unlikely to work well on this song.
    func guitarWarning(_ found: GuitarSplit) -> String {
        switch found.reason {
        case "mono": return t("Gitar terdengar sama di kiri dan kanan (satu bagian, atau mix mono), jadi melodi dan ritem sulit dibedakan.",
                              "The guitar sounds the same on both sides (one part, or a mono mix), so lead and rhythm can hardly be told apart.")
        case "lead_side": return t("Solo tampaknya berada di satu sisi, jadi sebagian besar akan tetap terdengar di Ritem.",
                                   "The solo seems to sit off to one side, so much of it will stay in Rhythm.")
        case "no_middle": return t("Tidak ada bagian yang berdiri sendiri di tengah, jadi mungkin tidak ada gitar melodi terpisah.",
                                   "Nothing sits alone in the middle, so there may be no separate lead guitar here.")
        default: return ""
        }
    }

    /// Moves a cue to exactly `time`, within the song.
    func moveCue(_ index: Int, to time: Double) {
        guard let song, line.cues.indices.contains(index) else { return }
        edit("move_cue", ["index": index, "t": min(max(0, time), song.seconds)])
    }

    /// Moves a cue to the playhead, the way a new cue would start there.
    func moveCueToPlayhead(_ index: Int) { moveCue(index, to: player.position + AppModel.edge) }

    /// Moves a cue to the next beat (`step` 1) or the previous one (`step` -1).
    func moveCue(_ index: Int, beats step: Int) {
        guard line.cues.indices.contains(index) else { return }
        let time = line.cues[index].t
        let beat = step > 0 ? lowerBound(line.beats, time + 0.02) : lowerBound(line.beats, time - 0.02) - 1
        if line.beats.indices.contains(beat) { moveCue(index, to: line.beats[beat]) }
    }

    // MARK: - Recorded cue voices

    /// Longest take; the helper keeps the same.
    static let takeSeconds = 6.0

    /// Adds a cue at the playhead and records its voice straight away.
    func addCueAndRecord() {
        guard let song, !preview, recordingCue == nil else { return stopRecording() }
        let at = player.position
        var all: [String: Any] = ["word": t("Bagian", "Section")]
        all["song"] = song.song
        all["action"] = "add_cue"
        all["key"] = practice.key
        all["at"] = at
        Task {
            do {
                let new: Line = try await helper.ask("edit", all)
                guard self.song?.song == song.song else { return }
                line = new
                loadVoices()
                // add_cue may have snapped to a beat, so take the cue nearest the playhead.
                if let index = new.cues.indices.min(by: { abs(new.cues[$0].t - at) < abs(new.cues[$1].t - at) }) {
                    record(cue: index)
                }
            } catch {
                note = message(error)
            }
        }
    }

    /// Starts recording a voice for the cue, or stops a recording that is running.
    func record(cue index: Int) {
        if recordingCue != nil { return stopRecording() }
        guard song != nil, !preview, line.cues.indices.contains(index) else { return }
        Task {
            guard await microphoneAllowed() else {
                problem = t("StemSplitterZ belum boleh memakai mikrofon. Izinkan di Pengaturan Sistem › Privasi & Keamanan › Mikrofon.",
                            "StemSplitterZ may not use the microphone yet. Allow it in System Settings › Privacy & Security › Microphone.")
                return
            }
            player.pause() // the music must not end up in the take
            let file = FileManager.default.temporaryDirectory.appendingPathComponent("ssz-take-\(UUID().uuidString).wav")
            let format: [String: Any] = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 44100,
                                         AVNumberOfChannelsKey: 1, AVLinearPCMBitDepthKey: 16,
                                         AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false]
            guard let recorder = try? AVAudioRecorder(url: file, settings: format),
                  recorder.record(forDuration: AppModel.takeSeconds) else {
                problem = t("Mikrofon tidak bisa dibuka.", "The microphone couldn't be opened.")
                return
            }
            // The recorder says when its file is complete, whether stopped or at the time limit.
            takeDone.finished = { [weak recorder] whole in
                MainActor.assumeIsolated {
                    if let recorder { self.finishTake(recorder, whole: whole) }
                }
            }
            recorder.delegate = takeDone
            self.recorder = recorder
            take = file
            recordingCue = index
            problem = nil
        }
    }

    /// Stops the recording; the take is kept once the recorder has finished writing it.
    func stopRecording() {
        recorder?.stop()
    }

    private func finishTake(_ finished: AVAudioRecorder, whole: Bool) {
        guard finished === recorder, let take, let index = recordingCue, let song else { return }
        recorder = nil
        self.take = nil
        recordingCue = nil
        guard whole else {
            problem = t("Rekaman gagal. Coba lagi.", "The recording failed. Try again.")
            try? FileManager.default.removeItem(at: take)
            return
        }
        setVoice(cue: index, path: take.path, song: song.song) {
            try? FileManager.default.removeItem(at: take)
        }
    }

    /// The cue says its name again instead of the recording.
    func clearVoice(cue index: Int) {
        guard let song, !preview else { return }
        setVoice(cue: index, path: "", song: song.song) {}
    }

    /// Plays the cue's voice once, through the Mac's own output.
    func hearVoice(cue index: Int) {
        guard line.cues.indices.contains(index), let file = voices[voiceKey(line.cues[index])] else { return }
        hearing?.stop()
        hearing = NSSound(contentsOfFile: file, byReference: true)
        hearing?.play()
    }

    private func setVoice(cue index: Int, path: String, song name: String, then: @escaping () -> Void) {
        Task {
            do {
                let new: Line = try await helper.ask("cue_voice", ["song": name, "index": index, "path": path, "key": practice.key])
                if song?.song == name {
                    line = new
                    loadVoices()
                }
            } catch let failure as Helper.Failure where failure.code == "empty" {
                problem = t("Tidak ada suara yang terekam. Coba lagi lebih dekat ke mikrofon.",
                            "Nothing was heard. Try again closer to the microphone.")
            } catch {
                problem = message(error)
            }
            then()
        }
    }

    private func microphoneAllowed() async -> Bool {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: return true
        case .notDetermined: return await AVCaptureDevice.requestAccess(for: .audio)
        default: return false
        }
    }

    func tapTempo() {
        guard !preview else { return }
        let now = Date()
        if let last = taps.last, now.timeIntervalSince(last) > 2 { taps = [] }
        taps.append(now)
        note = t("Terus ketuk mengikuti lagu (\(taps.count))", "Keep tapping along (\(taps.count))")
        tapTask?.cancel()
        tapTask = Task {
            try? await Task.sleep(nanoseconds: 1_600_000_000)
            if Task.isCancelled { return }
            let list = taps
            taps = []
            guard list.count >= 4 else {
                note = ""
                return
            }
            let gaps = zip(list.dropFirst(), list).map { $0.timeIntervalSince($1) }.sorted()
            // Tapped along to slowed music, so scale back to the song's own tempo.
            let tempo = 60 / gaps[gaps.count / 2] * 100 / Double(practice.speed)
            if (30...300).contains(tempo) { edit("detect_beats", ["bpm": tempo]) }
        }
    }

    /// From one cue to the next. Before the first cue counts as a section too.
    private func section(at time: Double) -> ClosedRange<Double>? {
        guard let song else { return nil }
        var edges: [Double] = [0]
        edges += line.cues.map { max(0, $0.t - AppModel.edge) }
        edges.append(song.seconds)
        var index = 0
        while index < edges.count - 2, edges[index + 1] <= time + 0.001 { index += 1 }
        return edges[index + 1] - edges[index] > 0.25 ? edges[index]...edges[index + 1] : nil
    }

    // MARK: - A tempo from a bar, by hand

    /// Where a new tempo is to start (a bar line, the one nearest where the metronome track was
    /// Option-clicked), the tempo, and the last bar it runs to.
    struct TempoPoint: Equatable {
        var bar: Int
        var t: Double
        var bpm: Int
        var until: Int
    }

    @Published var tempoPoint: TempoPoint? { didSet { if tempoPoint != oldValue { previewClick() } } }
    private var clickPreview: Task<Void, Never>?

    /// The click follows the beats being edited, so a new tempo can be heard before it is set: a moment after
    /// the last change, not at every keystroke or step of a drag.
    private func previewClick() {
        clickPreview?.cancel()
        clickPreview = Task {
            try? await Task.sleep(nanoseconds: 250_000_000)
            guard !Task.isCancelled else { return }
            rebuild()
        }
    }

    /// A new tempo for bars `from` to `to`, as typed in Fix the beat: shown and heard as Option-clicking the
    /// metronome track does. The numbers are kept as typed (a bar number half typed is still a number).
    func setTempoPoint(from: Int, to: Int, bpm: Int) {
        guard !preview, line.beats.count > line.perBar else { return }
        tempoPoint = TempoPoint(bar: from, t: barTime(min(max(1, from), lastBar)), bpm: bpm, until: to)
    }

    /// A new tempo from the bar line nearest `time`: at first the tempo there, up to the next tempo mark.
    func makeTempoPoint(at time: Double) {
        guard !preview, let bar = bar(near: time) else { return }
        let next = line.tempos.first { $0.bar > bar }?.bar ?? lastBar + 1
        let start = barTime(bar)
        let bpm = tempo(at: start + AppModel.edge, line) ?? line.bpm
        tempoPoint = TempoPoint(bar: bar, t: start, bpm: Int(bpm.rounded()), until: max(bar, next - 1))
    }

    /// Moves where the new tempo starts to the bar line nearest `time`; the bar it runs to stays.
    func moveTempoPoint(start time: Double) {
        guard var point = tempoPoint, let bar = bar(near: time) else { return }
        point.bar = min(bar, point.until)
        point.t = barTime(point.bar)
        tempoPoint = point
    }

    /// Moves where the new tempo ends to the bar line nearest `time`.
    func moveTempoPoint(end time: Double) {
        guard var point = tempoPoint, let bar = bar(near: time, last: lastBar + 1) else { return }
        point.until = max(point.bar, bar - 1)
        tempoPoint = point
    }

    /// Moves the whole stretch, as many bars long as it is, so it starts at the bar line nearest `time`.
    func moveTempoPoint(to time: Double, from point: TempoPoint) {
        guard var moved = tempoPoint, let bar = bar(near: time) else { return }
        let length = point.until - point.bar
        moved.bar = min(bar, max(1, lastBar - length))
        moved.until = moved.bar + length
        moved.t = barTime(moved.bar)
        tempoPoint = moved
    }

    /// The last bar of the song, numbered as the ruler numbers them.
    var lastBar: Int { max(1, (line.beats.count - 1 - line.downbeat) / max(1, line.perBar) + 1) }

    /// When a bar starts; past the last one, the song's last beat.
    func barTime(_ bar: Int) -> Double {
        let index = line.downbeat + (bar - 1) * max(1, line.perBar)
        return line.beats.isEmpty ? 0 : line.beats[min(max(0, index), line.beats.count - 1)]
    }

    /// The bar whose start is nearest `time`, from bar 1 to `last` (the last bar unless given).
    func bar(near time: Double, last: Int? = nil) -> Int? {
        guard line.beats.count > line.perBar else { return nil }
        let bars = 1...(last ?? lastBar)
        return bars.min { abs(barTime($0) - time) < abs(barTime($1) - time) }
    }

    /// The beats and tempo marks to draw: while a new tempo is being set, the bars it is for at that tempo,
    /// spaced as Set tempo (timeline.set_tempo) spaces them, so the grid shows what ✓ will do.
    var shownLine: Line {
        guard let point = tempoPoint, (20...400).contains(point.bpm) else { return line }
        let beats = line.beats, perBar = max(1, line.perBar)
        let a = line.downbeat + (point.bar - 1) * perBar, b = line.downbeat + max(point.bar, point.until) * perBar
        guard a >= 0, a < beats.count - 1 else { return line }
        let start = beats[a]
        var new: [Double], gained = 0, bpm = Double(point.bpm)
        if b < beats.count {
            let span = beats[b] - start
            let bars = max(1, Int((span * bpm / 60 / Double(perBar)).rounded()))
            new = (0..<bars * perBar).map { start + span * Double($0) / Double(bars * perBar) }
            gained = bars - (b - a) / perBar
            bpm = 60 * Double(bars * perBar) / span
            new += beats[b...]
        } else {
            let pace = 60 / bpm
            new = (0...Int((beats[beats.count - 1] - start) / pace + 0.5)).map { start + pace * Double($0) }
        }
        var shown = line
        shown.beats = Array(beats[..<a]) + new
        shown.tempos = line.tempos.filter { $0.bar < point.bar } + [TempoMark(bar: point.bar, t: start, bpm: bpm.rounded())]
            + (b < beats.count ? line.tempos.filter { $0.bar > point.until }.map {
                TempoMark(bar: $0.bar + gained, t: $0.t, bpm: $0.bpm) } : [])
        return shown
    }

    /// The tempo Set tempo will give bars `from` to `to` when asked for `bpm`: the whole bars nearest it fill the
    /// time the band takes over them (timeline.set_tempo), so it is `bpm` only if `bpm` fits the music there.
    /// Nil to the end of the song (exactly `bpm` there) or for bars the song has not got.
    func fittedTempo(from: Int, to: Int, bpm: Int) -> Double? {
        let beats = line.beats, perBar = max(1, line.perBar)
        let a = line.downbeat + (min(from, to) - 1) * perBar, b = line.downbeat + max(from, to) * perBar
        guard (20...400).contains(bpm), a >= 0, a < beats.count - 1, b < beats.count else { return nil }
        let span = beats[b] - beats[a]
        let bars = max(1, Int((span * Double(bpm) / 60 / Double(perBar)).rounded()))
        return 60 * Double(bars * perBar) / span
    }

    func applyTempoPoint() {
        guard let point = tempoPoint else { return }
        edit("set_tempo", ["from_bar": point.bar, "to_bar": max(point.bar, point.until), "bpm": point.bpm])
        tempoPoint = nil
    }

    func removeTempoPoint() { tempoPoint = nil }

    // MARK: - Tone clips

    /// A few seconds of one stem, to hear on its own and save as a WAV: for instance to search for
    /// the closest amp captures (a NAM capture itself needs the dry guitar, which a recording lacks).
    struct Clip: Equatable {
        var stem: Source
        var start: Double
        var end: Double
        var length: Double { end - start }
    }

    static let clipShortest = 5.0, clipLongest = 20.0, clipFirst = 10.0

    @Published var clip: Clip? { didSet { if clip != oldValue { prepareClipFile() } } }
    /// The clip as a file to drag into TONE3000's search by audio, once it is written; nil while it is not.
    @Published private(set) var clipFile: URL?
    private var clipFileTask: Task<Void, Never>?
    @Published var previewingClip = false
    private var loopBeforeClip: ClosedRange<Double>?

    /// A new clip on `stem`'s track, from `time`, ten seconds long.
    func makeClip(on stem: Source, at time: Double) {
        guard let song, !preview, stem.isStem, stem != .kick || song.kick, stem != .lead || song.lead else { return }
        stopClipPreview()
        let length = min(AppModel.clipFirst, song.seconds)
        let start = min(max(0, time), max(0, song.seconds - length))
        clip = Clip(stem: stem, start: start, end: start + length)
    }

    func moveClip(to start: Double) {
        guard var moved = clip, let song else { return }
        let length = moved.length
        moved.start = min(max(0, start), max(0, song.seconds - length))
        moved.end = moved.start + length
        clip = moved
        if previewingClip { loopClip() }
    }

    /// Moves one edge, keeping the clip 5 to 20 seconds long and inside the song.
    func resizeClip(start: Double? = nil, end: Double? = nil) {
        guard var sized = clip, let song else { return }
        if let start { sized.start = min(max(0, start, sized.end - AppModel.clipLongest), sized.end - AppModel.clipShortest) }
        if let end { sized.end = max(min(song.seconds, end, sized.start + AppModel.clipLongest), sized.start + AppModel.clipShortest) }
        clip = sized
        if previewingClip { loopClip() }
    }

    func removeClip() {
        stopClipPreview()
        clip = nil
    }

    func toggleClipPreview() {
        if previewingClip { stopClipPreview() } else { startClipPreview() }
    }

    /// The clip's track alone, round and round over the clip. The song's own loop, mute and solo come back after.
    private func startClipPreview() {
        guard let clip, !previewingClip else { return }
        loopBeforeClip = loop
        previewingClip = true
        loopClip()
        applyLevels()
        player.seek(clip.start)
        if !player.playing && outputs > 0 { player.play(countIn: false) }
    }

    private func loopClip() {
        guard let clip else { return }
        loop = clip.start...clip.end
        rebuild()
    }

    func stopClipPreview() {
        guard previewingClip else { return }
        player.pause()
        previewingClip = false
        loop = loopBeforeClip
        loopBeforeClip = nil
        applyLevels()
        rebuild()
    }

    /// Saves the clip, as the stem was split (normal speed and key), as a 24-bit WAV.
    /// Writes the clip, a moment after it last changed, as a file to drag out: mono at 48 kHz, as TONE3000's
    /// search by audio takes it, in a folder of its own among the Mac's temporary files.
    private func prepareClipFile() {
        clipFileTask?.cancel()
        if let old = clipFile { try? FileManager.default.removeItem(at: old.deletingLastPathComponent()) }
        clipFile = nil
        guard let clip, let song else { return }
        clipFileTask = Task {
            try? await Task.sleep(nanoseconds: 300_000_000) // not at every step of a drag
            guard !Task.isCancelled else { return }
            func time(_ seconds: Double) -> String {
                let whole = Int(seconds.rounded())
                return "\(whole / 60)m\(String(format: "%02d", whole % 60))s"
            }
            // A folder for each one: a clip moved by less than a second has the same name as the one before it.
            let folder = FileManager.default.temporaryDirectory
                .appendingPathComponent("StemSplitterZ clips", isDirectory: true).appendingPathComponent(UUID().uuidString)
            try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let name = "\(song.song) – \(self.name(clip.stem)) \(time(clip.start))–\(time(clip.end)).wav"
            let params: [String: Any] = ["song": song.song, "stem": clip.stem.code, "start": clip.start, "end": clip.end,
                                         "path": folder.appendingPathComponent(name).path, "search": true]
            guard let path: String = try? await helper.ask("export_clip", params), !Task.isCancelled, self.clip == clip else {
                try? FileManager.default.removeItem(at: folder) // the clip moved on while it was written
                return
            }
            clipFile = URL(fileURLWithPath: path)
        }
    }

    func toggleLoop() {
        guard !preview else { return }
        loop = loop == nil ? section(at: player.position) : nil
        rebuild()
    }

    func jump(_ index: Int) {
        guard line.cues.indices.contains(index) else { return }
        let time = max(0, line.cues[index].t - AppModel.edge)
        if loop != nil {
            loop = section(at: time)
            rebuild()
        }
        player.seek(time)
        reveal(time)
    }

    private func voiceKey(_ cue: Cue) -> String { cue.voice.map { "take|" + $0 } ?? lang + "|" + cue.name }

    private func loadVoices() {
        let missing = line.cues.filter { voices[voiceKey($0)] == nil }
        guard !missing.isEmpty else {
            rebuild()
            return
        }
        let spoken = lang
        Task {
            for cue in missing {
                if let take = cue.voice, let folder = song?.folder {
                    voices[voiceKey(cue)] = folder + "/.ssz-voices/" + take
                } else if let file: String = try? await helper.ask("voice", ["text": cue.name, "lang": spoken]) {
                    voices[spoken + "|" + cue.name] = file
                }
            }
            rebuild()
        }
    }

    // MARK: - Outputs

    func route(of source: Source) -> [Int] { routes[source.code] ?? [1, 2] }

    func isLost(_ source: Source) -> Bool { outputs > 0 && (route(of: source).max() ?? 0) > outputs }

    private func applyRoute(_ source: Source) { player.route(source, to: route(of: source)) }

    func setRoutes(_ new: [String: [Int]]) {
        routes = new.filter { $0.value != [1, 2] }
        for source in Source.allCases { applyRoute(source) }
        saveSettings(["routes": routes])
    }

    func setRoute(_ source: Source, _ outputs: [Int]) {
        var new = routes
        new[source.code] = outputs
        setRoutes(new)
    }

    func stageSetup() {
        if outputs >= 3 {
            let pair = outputs >= 4 ? [3, 4] : [3]
            setRoutes(["click": pair, "cue": pair])
        } else {
            var new = ["click": [1], "cue": [1]]
            for stem in Source.stems { new[stem.code] = [2] }
            setRoutes(new)
        }
    }

    /// The high-quality model, when this Mac can run it.
    var highQuality: ModelOption? { hello?.models.first { $0.id == "bs-roformer-sw" && $0.available } }

    // MARK: - The kick, split off the drums

    /// DrumSep, when this Mac can run it.
    var kickModel: ModelOption? { hello?.models.first { $0.id == "drumsep" && $0.available } }

    /// How far the kick split of the open song is, while it runs.
    @Published var kickProgress: (stage: String, progress: Double)?

    /// The Kick track shows once the song has a kick, and empty while it is to come: during a split
    /// with the setting on, and for a song that was split with it.
    var showsKick: Bool {
        song?.kick == true || splittingKick || song?.planned.contains("kick") == true || (preview && kickOn && kickModel != nil)
    }

    /// What the empty Kick track says until the kick is apart.
    var kickWaiting: String {
        if preview { return t("Kick dipisahkan setelah lagu selesai dipisahkan.", "The kick is split off after the song is split.") }
        guard let now = kickProgress else { return t("Kick masih di dalam Drum.", "The kick is still in the drums.") }
        return (now.stage == "fetching" ? t("Mengunduh DrumSep (sekali saja)… ", "Downloading DrumSep (only once)… ")
                                        : t("Memisahkan kick dari drum… ", "Splitting the kick off the drums… "))
            + "\(Int(now.progress * 100))%"
    }

    func choose(kick on: Bool) {
        kickOn = on
        saveSettings(["kick": on])
    }

    /// Splits the kick off the drums of a song made before (or without) the setting.
    func splitKick() {
        guard let song, !preview, !song.kick, !splittingKick else { return }
        Task {
            do {
                let _: KickJob = try await helper.ask("split_kick", ["song": song.song])
                watchKick(song.song)
            } catch let failure as Helper.Failure where failure.code == "empty" {
                problem = t("Stem drum lagu ini kosong, jadi tidak ada kick untuk dipisahkan.",
                            "This song's drum stem is silent, so there is no kick to split off.")
            } catch {
                problem = message(error)
            }
        }
    }

    /// Follows the kick being split off this song's drums, and takes it in when it is ready.
    private func watchKick(_ name: String) {
        guard song?.kick == false else { return }
        Task {
            var job: KickJob
            do { job = try await helper.ask("kick_status", ["song": name]) } catch { return }
            // Chosen when the song was split, but cut short (the app quit): it starts again now.
            if job.state != "working" && job.state != "done" && song?.planned.contains("kick") == true && kickModel != nil {
                guard let started: KickJob = try? await helper.ask("split_kick", ["song": name]) else { return } // silent drums
                job = started
            }
            if job.state == "done" { return await adoptKick(name) } // finished while the song was closed
            guard job.state == "working" else { return }
            splittingKick = true
            defer {
                splittingKick = false
                kickProgress = nil
            }
            while job.state == "working" {
                guard song?.song == name else { return }
                kickProgress = (job.stage, job.progress)
                note = (job.stage == "fetching"
                        ? t("Mengunduh DrumSep (sekali saja)… ", "Downloading DrumSep (only once)… ")
                        : t("Memisahkan kick dari drum… ", "Splitting the kick off the drums… "))
                    + "\(Int(job.progress * 100))%"
                try? await Task.sleep(nanoseconds: 400_000_000)
                guard let next: KickJob = try? await helper.ask("kick_status", ["song": name]) else { return }
                job = next
            }
            guard song?.song == name else { return }
            if job.state == "failed" {
                note = message(Helper.Failure(code: job.error ?? "internal"))
                return
            }
            await adoptKick(name)
        }
    }

    /// The song now has seven stems: the kick inherits the drums' level, mute, solo and output,
    /// and takes over with no gap.
    private func adoptKick(_ name: String) async {
        guard let fresh: Song = try? await helper.ask("song", ["song": name]), fresh.kick,
              let ready: PracticeReply = try? await helper.ask(
                "practice", ["song": name, "speed": practice.speed, "key": practice.key]),
              song?.song == name else { return }
        levels[.kick] = levels[.drums] ?? 1
        if muted.contains(.drums) { muted.insert(.kick) }
        if soloed.contains(.drums) { soloed.insert(.kick) }
        if routes[Source.kick.code] == nil, let drums = routes[Source.drums.code] {
            var new = routes
            new[Source.kick.code] = drums
            setRoutes(new)
        }
        applyLevels()
        applyRoute(.kick)
        song?.kick = true
        song?.peaks = fresh.peaks
        wave = nil
        loadWave(name)
        if let fresher: Hello = try? await helper.ask("hello") { hello = fresher } // DrumSep may be downloaded now
        note = t("Kick sudah terpisah dari drum.", "The kick is now apart from the drums.")
        if ready.state == "ready" {
            files = ready.files
            rebuild() // the same family: kick + drums take over from the whole kit with no gap
        } else {
            practiceTask?.cancel()
            practiceTask = Task { await prepare(practice) } // another speed or key: rendered first
        }
    }

    func choose(splitModel id: String) {
        splitModel = id
        saveSettings(["model": id])
    }

    func choose(device uid: String) {
        deviceChoice = uid
        saveSettings(["device": uid])
        checkDevices()
    }

    /// Follows the Mac as devices come and go. Playback carries on where it was; the
    /// engine keeps click and cues silent if their outputs are gone.
    private func checkDevices() {
        seenChanges = Player.deviceChanges
        devices = Player.devices()
        let target = devices.first { $0.uid == deviceChoice } ?? devices.first { $0.isDefault } ?? devices.first
        if let target, let open = openDevice, target.uid == open.uid, target.outputs == open.outputs { return }
        openDevice = nil
        if let target, player.open(target.uid) { openDevice = target }
        outputs = player.outputs
    }

    var deviceMissing: Bool { !deviceChoice.isEmpty && !devices.contains { $0.uid == deviceChoice } }

    func testOutputs() {
        player.pause()
        testTask?.cancel()
        testTask = Task {
            for output in 1...max(1, outputs) {
                note = t("Bunyi di output \(output)", "Sound on output \(output)")
                player.test(output: output)
                try? await Task.sleep(nanoseconds: 1_100_000_000)
                if Task.isCancelled { return }
            }
            note = ""
        }
    }

    // MARK: - Words

    func name(_ source: Source) -> String {
        switch source {
        case .drums: return t("Drum", "Drums")
        case .kick: return "Kick"
        case .lead: return t("Gitar melodi", "Lead guitar")
        case .bass: return "Bass"
        case .vocals: return t("Vokal", "Vocals")
        case .guitar: return song?.lead == true ? t("Gitar ritem", "Rhythm guitar") : t("Gitar", "Guitar")
        case .piano: return "Piano"
        case .other: return t("Lainnya", "Other")
        case .click: return t("Metronom", "Metronome")
        case .cue: return t("Cue", "Cues")
        }
    }

    var stageText: String {
        switch job?.stage {
        case "downloading": return t("Mengunduh audio", "Downloading audio") + " \(Int((job?.progress ?? 0) * 100))%"
        case "reading": return t("Membaca lagu", "Reading the song")
        case "model": return t("Menyiapkan model", "Preparing the model")
        case "fetching": return t("Mengunduh model kualitas tinggi (sekali saja)", "Downloading the high-quality model (only once)") + " \(Int((job?.progress ?? 0) * 100))%"
        case "ffmpeg": return t("Mengunduh ffmpeg (sekali saja)", "Downloading ffmpeg (only once)") + " \(Int((job?.progress ?? 0) * 100))%"
        case "separating": return t("Memisahkan stem", "Splitting stems") + " \(Int((job?.progress ?? 0) * 100))%"
        case "saving": return t("Menyimpan stem, ketukan, dan akor", "Saving stems, beats and chords")
        default: return t("Membuka lagu", "Opening the song")
        }
    }

    /// After a model failed on this Mac's GPU: what the helper offers now, so its choices disappear at once.
    func recheckModels() async {
        guard let fresh: Hello = try? await helper.ask("hello") else { return }
        hello = fresh
        if highQuality == nil { splitModel = "htdemucs_6s" }
    }

    private func message(_ error: Error) -> String {
        switch (error as? Helper.Failure)?.code {
        case "download": return t("URL ini tidak bisa diunduh. Periksa kembali URL-nya.", "This URL couldn't be downloaded. Check the URL and try again.")
        case "format": return t("Format ini tidak didukung. Pakai WAV, FLAC, MP3, M4A, OGG, atau AIFF.", "This format isn't supported. Use WAV, FLAC, MP3, M4A, OGG or AIFF.")
        case "too_long": return t("Lagu ini terlalu panjang. Potong dulu, lalu coba lagi.", "This song is too long. Trim it, then try again.")
        case "too_big": return t("File ini terlalu besar. Coba versi FLAC atau MP3.", "This file is too large. Try a FLAC or MP3 version.")
        case "empty": return t("File ini tidak berisi audio.", "This file has no audio in it.")
        case "unreadable": return t("Lagu ini tidak bisa dibaca. File mungkin rusak atau dilindungi DRM.", "This song can't be read. The file may be damaged or DRM-protected.")
        case "model": return t("Model belum bisa dimuat. Sambungkan internet untuk mengunduhnya, lalu coba lagi.", "The model couldn't be loaded. Connect to the internet to download it, then try again.")
        case "gpu":
            Task { await recheckModels() }
            return t("Kartu grafis Mac ini tidak bisa menjalankan model ini, jadi model ini tidak ditawarkan lagi di Mac ini.",
                     "This Mac's graphics card couldn't run this model, so it won't be offered on this Mac again.")
        case "memory": return t("Memori tidak cukup. Tutup aplikasi lain atau pakai lagu yang lebih pendek.", "Not enough memory. Close other apps or use a shorter song.")
        case "silent_mix": return t("Semua stem dibisukan. Nyalakan minimal satu stem.", "Every stem is muted. Turn on at least one.")
        case "not_found": return t("Lagu ini sudah tidak ada di folder hasil.", "This song is no longer in the output folder.")
        case "practice": return t("Tempo atau nada ini gagal disiapkan. Tutup aplikasi lain, lalu coba lagi.", "This speed or key couldn't be prepared. Close other apps, then try again.")
        case "helper": return t("Mesin pemisah berhenti. Buka ulang StemSplitterZ.", "The splitting engine stopped. Open StemSplitterZ again.")
        default: return t("Ada yang gagal. Rinciannya di ~/Library/Logs/StemSplitterZ.log.", "Something failed. Details are in ~/Library/Logs/StemSplitterZ.log.")
        }
    }
}
