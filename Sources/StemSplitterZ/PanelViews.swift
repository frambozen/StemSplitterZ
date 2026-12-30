import SwiftUI

/// A titled group of controls in the sidebar.
struct SideSection<Content: View>: View {
    let title: String
    var detail = ""
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            (Text(title).font(.headline) + Text(detail.isEmpty ? "" : "  " + detail).foregroundColor(.secondary))
            content
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Sidebar buttons, one under the other at the same width.
struct SideButton: View {
    let title: String
    let action: () -> Void

    init(_ title: String, action: @escaping () -> Void) {
        self.title = title
        self.action = action
    }

    var body: some View {
        Button(action: action) { Text(title).frame(maxWidth: .infinity) }
    }
}

/// Splitting the guitar into lead and rhythm, and choosing which the Guitar track plays.
struct GuitarPartsView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        SideSection(title: model.t("Gitar melodi dan ritem", "Guitar lead and rhythm")) {
            if let found = model.song?.guitarSplit, model.song?.lead == true {
                Text(found.suitable
                     ? model.t("Gitar melodi dan ritem kini dua trek. Solo trek melodi untuk mempelajari solo; bisukan untuk memainkannya sendiri.",
                               "Lead and rhythm guitar are two tracks now. Solo the lead to learn it; mute it to play it yourself.")
                       + (found.method == "model" ? model.t(" Dipisahkan dengan model AI.", " Split with the AI model.")
                                                  : model.t(" Dipisahkan menurut stereo.", " Split by the stereo mix."))
                     : model.guitarWarning(found))
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                SideButton(model.t("Gabungkan menjadi satu gitar", "Merge into one guitar")) { model.mergeGuitar() }
                    .disabled(model.splittingGuitar)
                    .help(model.t("Gitar melodi dan ritem kembali menjadi satu trek Gitar; bisa dipisahkan lagi kapan saja.",
                                  "Lead and rhythm become one Guitar track again; you can split it again any time."))
                Divider()
                Text(model.t("Kurang bersih? Pisahkan lagi:", "Not clean enough? Split again:")).font(.callout).foregroundStyle(.secondary)
                splitControls(again: true)
            } else {
                Text(model.t("Pisahkan stem gitar menjadi melodi (solo) dan ritem.",
                             "Split the guitar stem into lead (solo) and rhythm."))
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                splitControls(again: false)
            }
        }
    }

    @ViewBuilder
    private func splitControls(again: Bool) -> some View {
        if let best = model.leadModel {
            Picker(model.t("Cara", "Method"), selection: $model.guitarBy) {
                Text(model.t("Model AI", "AI model")).tag("model")
                Text("Stereo").tag("stereo")
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            Text(model.guitarBy == "model"
                 ? model.t("Model yang dilatih mengenali gitar melodi.", "A model trained to hear a lead guitar.")
                   + (best.slow == true ? model.t(" Beberapa menit per lagu di Mac ini.", " A few minutes per song on this Mac.")
                                        : model.t(" Sekitar satu menit per lagu.", " About a minute per song."))
                   + (best.ready ? "" : model.t(" Unduhan 337 MB saat pertama kali.", " Downloads 337 MB the first time."))
                   + model.t(" Lisensinya belum pasti, jadi pakai untuk keperluan pribadi saja.", " Its licence is unverified, so keep it to personal use.")
                 : model.t("Menurut posisi di stereo: cepat, paling cocok untuk ritem gitar di kiri dan kanan dengan solo di tengah.",
                           "By position in the stereo mix: quick, best with rhythm guitars left and right and the solo in the middle."))
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        SideButton(model.splittingGuitar ? model.t("Memisahkan…", "Splitting…")
                   : again ? model.t("Pisahkan lagi", "Split again") : model.t("Pisahkan gitar", "Split the guitar")) {
            model.splitGuitar()
        }
        .disabled(model.splittingGuitar)
    }
}

/// For a song whose kick is still in its drums: splitting it off, once.
struct KickView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        if let drumsep = model.kickModel, model.song?.kick == false {
            Divider()
            SideSection(title: "Kick") {
                Text(model.t("Pisahkan kick dari drum menjadi trek sendiri.", "Split the kick off the drums into a track of its own.")
                     + (drumsep.slow == true ? model.t(" Beberapa menit di Mac ini.", " A few minutes on this Mac.")
                                             : model.t(" Sekitar satu menit.", " About a minute."))
                     + (drumsep.ready ? "" : model.t(" Unduhan 437 MB saat pertama kali.", " Downloads 437 MB the first time."))
                     + model.t(" Lisensi DrumSep tidak diketahui, jadi pakai untuk keperluan pribadi saja.",
                               " DrumSep's licence is unknown, so keep it to personal use."))
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                SideButton(model.splittingKick ? model.t("Memisahkan…", "Splitting…") : model.t("Pisahkan kick", "Separate the kick")) {
                    model.splitKick()
                }
                .disabled(model.splittingKick)
            }
        }
    }
}

struct OutputsView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        SideSection(title: model.t("Output audio", "Audio outputs"),
                    detail: model.t("\(model.outputs) tersedia", "\(model.outputs) available")) {
            Picker(model.t("Perangkat", "Device"), selection: Binding(get: { model.deviceChoice }, set: { model.choose(device: $0) })) {
                Text(model.t("Ikuti output Mac", "Follow the Mac's output")).tag("")
                ForEach(model.devices) { device in
                    Text("\(device.name) (\(device.outputs))").tag(device.uid)
                }
                if model.deviceMissing {
                    Text(model.t("Tidak tersambung", "Not connected")).tag(model.deviceChoice)
                }
            }
            .labelsHidden()
            Text(help).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            SideButton(stage) { model.stageSetup() }
            SideButton(model.t("Semua ke 1–2", "Everything to 1–2")) { model.setRoutes([:]) }
            SideButton(model.t("Tes output", "Test outputs")) { model.testOutputs() }.disabled(model.outputs == 0)
        }
    }

    private var stage: String {
        model.outputs > 2
            ? model.t("Setelan panggung (cue + klik ke 3–4)", "Stage setup (cues + click to 3–4)")
            : model.t("Setelan panggung (cue + klik kiri, musik kanan)", "Stage setup (cues + click left, music right)")
    }

    private var help: String {
        model.outputs > 2
            ? model.t("Setelan panggung memindahkan cue dan metronom ke output 3–4, jadi penonton hanya mendengar musik.",
                      "Stage setup moves cues and metronome to outputs 3–4, so the audience hears only the music.")
            : model.t("Perangkat ini punya 2 output. Setelan panggung menaruh cue dan metronom di kiri, musik di kanan.",
                      "This device has 2 outputs. Stage setup puts cues and metronome on the left and music on the right.")
    }
}

struct FixBeatView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        SideSection(title: model.t("Perbaiki ketukan", "Fix the beat"), detail: tempo) {
            if !model.line.sure || model.line.beats.isEmpty {
                Text(model.t("Ketukan lagu ini kurang jelas, jadi kliknya mungkin meleset.",
                             "This song's beat is hard to hear, so the click may be off."))
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 8) {
                SideButton(model.t("½ tempo", "Half tempo")) { model.edit("half") }.disabled(model.line.bpm < 50)
                SideButton(model.t("2× tempo", "Double tempo")) { model.edit("double") }
                    .disabled(model.line.bpm > 170 || model.line.beats.isEmpty)
            }
            // Only the section at the playhead (its tempo marks within 15% of each other): a slow intro
            // counted in eighths, or a fast part counted in half time.
            HStack(spacing: 8) {
                SideButton(model.t("½ di bagian ini", "½ here")) { model.edit("half_here") }
                    .help(model.t("Setengahkan tempo bagian ini saja", "Halve the tempo of this section only"))
                SideButton(model.t("2× di bagian ini", "2× here")) { model.edit("double_here") }
                    .help(model.t("Gandakan tempo bagian ini saja", "Double the tempo of this section only"))
            }
            .disabled(model.line.beats.isEmpty)
            TempoByHand(playhead: model.playhead)
            HStack(spacing: 8) {
                SideButton(model.t("Ini ketukan 1", "This is beat 1")) { model.edit("beat_one") }.disabled(model.line.beats.isEmpty)
                SideButton(model.t("Ketuk tempo", "Tap tempo")) { model.tapTempo() }
            }
            Picker(model.t("Birama", "Time signature"),
                   selection: Binding(get: { model.line.perBar }, set: { model.edit("meter", ["per_bar": $0]) })) {
                ForEach(2..<8, id: \.self) { Text("\($0)/\($0 == 6 ? 8 : 4)").tag($0) }
            }
            .help(model.t("Ketukan per bar. Ditemukan sendiri; pilihan di sini tetap dipakai saat Deteksi ulang.",
                          "Beats per bar. Found on its own; a choice made here is kept by Detect again."))
            SideButton(model.t("Deteksi ulang", "Detect again")) { model.edit("detect_beats") }.disabled(model.busy)
        }
    }

    private var tempo: String {
        guard model.line.bpm > 0 else { return "" }
        let own = Int(model.line.bpm.rounded())
        let speed = model.practice.speed
        // Six beats a bar are eighths (6/8); the others quarters.
        let meter = " · \(model.line.perBar)/\(model.line.perBar == 6 ? 8 : 4)"
        if speed == 100 { return "\(own) BPM" + meter }
        return "\(Int((model.line.bpm * Double(speed) / 100).rounded())) BPM (\(own) × \(speed)%)" + meter
    }
}

/// Some bars at one tempo, by hand: where the ruler's tempo marks are wrong, a section's tempo is set, a
/// change is added (a stretch inside a section) or taken away (two sections at one tempo), or a wobble
/// is evened out. The bars before and after stay where they are on the music. The same new tempo as
/// Option-clicking the metronome track: editing either shows the bars, the grid and the click at it.
struct TempoByHand: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var playhead: Playhead
    @FocusState private var typing: Field?

    private enum Field { case from, to, bpm }

    /// The new tempo being edited, here or on the metronome track, or else the stretch at the playhead, as it
    /// moves: after a new tempo is set or left, the fields show where the playhead is now.
    private var shown: (from: Int, to: Int, bpm: Int) {
        if let point = model.tempoPoint { return (point.bar, point.until, point.bpm) }
        return tempoStretch(at: playhead.time + AppModel.edge, model.line) ?? (1, 1, 120)
    }

    var body: some View {
        let shown = shown
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 4) {
                Text(model.t("Bar", "Bars"))
                number(shown.from, width: 40, field: .from) { model.setTempoPoint(from: $0, to: shown.to, bpm: shown.bpm) }
                Text("–")
                number(shown.to, width: 40, field: .to) { model.setTempoPoint(from: shown.from, to: $0, bpm: shown.bpm) }
                Text("♩")
                number(shown.bpm, width: 44, field: .bpm) { model.setTempoPoint(from: shown.from, to: shown.to, bpm: $0) }
            }
            FitNote(from: shown.from, to: shown.to, bpm: shown.bpm).font(.callout)
            HStack(spacing: 8) {
                SideButton(model.t("Atur tempo", "Set tempo")) { set() }
                .help(model.t("Bar-bar ini pada tempo ini; bar sesudahnya tetap di tempatnya",
                              "These bars at this tempo; the bars after them stay where they are"))
                SideButton(model.t("Ratakan", "Even out")) {
                    model.edit("set_tempo", ["from_bar": shown.from, "to_bar": shown.to])
                    model.removeTempoPoint()
                }
                .help(model.t("Bar-bar ini pada satu tempo yang rata, sesuai musiknya",
                              "These bars at one even tempo, as the music has it"))
            }
            HStack(spacing: 8) {
                SideButton(model.t("Bagian di playhead", "Section at playhead")) {
                    model.removeTempoPoint() // the stretch at the playhead, not the one being edited
                    let stretch = self.shown
                    model.setTempoPoint(from: stretch.from, to: stretch.to, bpm: stretch.bpm)
                }
                SideButton(model.t("Urungkan", "Undo")) { model.edit("undo_beats") }.disabled(model.line.undo == 0)
            }
        }
        .disabled(model.line.beats.isEmpty)
        // Set or left (here, with the cross under the track, or Esc): the cursor leaves the fields too.
        .onChange(of: model.tempoPoint == nil) { _, gone in if gone { typing = nil } }
    }

    private func set() {
        if model.tempoPoint != nil {
            model.applyTempoPoint()
        } else {
            let stretch = shown
            model.edit("set_tempo", ["from_bar": stretch.from, "to_bar": stretch.to, "bpm": stretch.bpm])
        }
    }

    /// A number taken at each keystroke: a field's value otherwise waits for Return or for another field,
    /// and clicking Set tempo straight after typing would use the number from before. Typing shows the bars on
    /// the metronome track, the grid at the new tempo and the click following it; Return sets the tempo.
    private func number(_ value: Int, width: CGFloat, field: Field, change: @escaping (Int) -> Void) -> some View {
        // Only while the cursor is in it: a field also hands over its text as it is left, after the new tempo
        // was set or left, which would start it again.
        TextField("", text: Binding(get: { String(value) }, set: { text in
            if typing == field, let number = Int(text.filter(\.isNumber)) { change(number) }
        }))
            .textFieldStyle(.roundedBorder).multilineTextAlignment(.trailing).frame(width: width)
            .focused($typing, equals: field)
            .onSubmit { set() }
            .onExitCommand { // nothing typed yet, so no new tempo to leave: Esc still leaves the field
                typing = nil
                DispatchQueue.main.async { model.removeTempoPoint() } // after the field hands over its text
            }
    }
}

struct CueListView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        if !model.line.cues.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Text(model.name(.cue)).font(.headline)
                ForEach(Array(model.line.cues.enumerated()), id: \.element.t) { index, cue in
                    HStack(spacing: 12) {
                        Text("\(index + 1)").monospacedDigit().frame(width: 22, alignment: .trailing)
                        CueName(name: cue.name) { model.edit("rename_cue", ["index": index, "name": $0]) }
                        CueTime(time: cue.t) { model.moveCue(index, to: $0) }
                        HStack(spacing: 4) {
                            Button { model.moveCue(index, beats: -1) } label: { Image(systemName: "chevron.left") }
                                .help(model.t("Ke ketukan sebelumnya", "To the previous beat"))
                            Button { model.moveCue(index, beats: 1) } label: { Image(systemName: "chevron.right") }
                                .help(model.t("Ke ketukan berikutnya", "To the next beat"))
                            Button(model.t("Di sini", "Here")) { model.moveCueToPlayhead(index) }
                                .help(model.t("Pindahkan cue ke posisi pemutaran", "Move the cue to the playhead"))
                        }
                        .disabled(model.recordingCue != nil)
                        VoiceButtons(index: index, recorded: cue.voice != nil)
                        Button(model.t("Hapus", "Delete")) { model.edit("remove_cue", ["index": index]) }
                            .disabled(model.recordingCue != nil)
                    }
                }
            }
        }
    }
}

/// Record, hear and undo the cue's own voice.
private struct VoiceButtons: View {
    @EnvironmentObject private var model: AppModel
    let index: Int
    let recorded: Bool

    var body: some View {
        let recording = model.recordingCue == index
        HStack(spacing: 6) {
            Button { model.record(cue: index) } label: {
                Label(recording ? model.t("Stop", "Stop") : (recorded ? model.t("Rekam ulang", "Re-record") : model.t("Rekam suara", "Record voice")),
                      systemImage: recording ? "stop.circle.fill" : "mic")
            }
            .tint(recording ? .red : nil)
            .foregroundStyle(recording ? Color.red : Color.primary)
            .disabled(model.recordingCue != nil && !recording)
            .help(model.t("Rekam suara pengumuman cue ini, maksimal 6 detik", "Record this cue's announcement, up to 6 seconds"))
            Button { model.hearVoice(cue: index) } label: { Image(systemName: "play.fill") }
                .help(model.t("Dengarkan suara cue", "Hear the cue's voice"))
                .disabled(model.recordingCue != nil)
            if recorded {
                Button { model.clearVoice(cue: index) } label: { Image(systemName: "arrow.uturn.backward") }
                    .help(model.t("Pakai nama yang diucapkan lagi", "Go back to the spoken name"))
                    .disabled(model.recordingCue != nil)
            }
        }
    }
}

/// A cue's time to the millisecond; saves when Return is pressed or the field is left.
private struct CueTime: View {
    let time: Double
    let save: (Double) -> Void
    @State private var text = ""
    @FocusState private var editing: Bool

    var body: some View {
        TextField("", text: $text)
            .textFieldStyle(.roundedBorder)
            .monospacedDigit()
            .multilineTextAlignment(.trailing)
            .frame(width: 92)
            .focused($editing)
            .help("m:ss.mmm")
            .onAppear { text = preciseClockText(time) }
            .onChange(of: time) { _, new in text = preciseClockText(new) }
            .onSubmit { editing = false } // gives the space bar back to playback
            .onChange(of: editing) { _, now in
                guard !now else { return }
                if let new = parseClock(text), abs(new - time) >= 0.0005 { save(new) } else { text = preciseClockText(time) }
            }
    }
}

/// Saves when Return is pressed or the field is left.
private struct CueName: View {
    let name: String
    let save: (String) -> Void
    @State private var text = ""
    @FocusState private var editing: Bool

    var body: some View {
        TextField("", text: $text)
            .textFieldStyle(.roundedBorder)
            .frame(width: 280)
            .focused($editing)
            .onAppear { text = name }
            .onChange(of: name) { _, new in text = new }
            .onSubmit { editing = false } // gives the space bar back to playback
            .onChange(of: editing) { _, now in
                if !now, text != name { save(text) }
            }
    }
}
