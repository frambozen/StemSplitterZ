import SwiftUI

private let controlWidth: CGFloat = 330

struct MixerView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        HStack(spacing: 0) {
            main
            if model.sidebarOn {
                Divider()
                SidebarView()
            }
        }
        .navigationSubtitle(model.note)
        .toolbar {
            ToolbarItem(placement: .navigation) { PlayButton(pulse: model.pulse) }
            ToolbarItem(placement: .principal) { PlaceView(playhead: model.playhead, pulse: model.pulse) }
            ToolbarItemGroup(placement: .primaryAction) {
                Group {
                    Button { model.saveMix() } label: { Label(model.t("Simpan mix ini", "Save this mix"), systemImage: "square.and.arrow.down") }
                        .help(model.t("Simpan mix ini", "Save this mix"))
                    Button { model.reveal() } label: { Label(model.t("Buka di Finder", "Show in Finder"), systemImage: "folder") }
                        .help(model.t("Buka di Finder", "Show in Finder"))
                }
                .disabled(model.preview)
                Button { model.sidebarOn.toggle() } label: { Label(model.t("Panel samping", "Sidebar"), systemImage: "sidebar.right") }
                    .help(model.sidebarOn ? model.t("Sembunyikan panel samping", "Hide the sidebar")
                                          : model.t("Tampilkan panel samping", "Show the sidebar"))
            }
        }
    }

    private var main: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(model.song?.song ?? "").font(.largeTitle.weight(.semibold)).lineLimit(2)
                        if let page = model.song?.url, let link = URL(string: page) {
                            Link(page, destination: link) // where the song came from; opens in the browser
                                .font(.callout)
                                .lineLimit(1)
                                .truncationMode(.middle)
                                .help(page)
                        }
                    }
                    Spacer()
                    if model.preview {
                        Button(model.t("Batalkan", "Cancel")) { model.cancelSplit() }
                    } else {
                        Button(model.t("Semua lagu", "All songs")) { model.goHome() }
                    }
                }
                if model.preview { ProgressView(value: model.job?.progress ?? 0) }
                if let problem = model.problem { Warning(problem) }
                LostView()
                BoardView(pulse: model.pulse)
                if !model.preview {
                    ChordsView(pulse: model.pulse)
                    TabSheet(pulse: model.pulse)
                    CueListView()
                }
                Text(model.t("Pintasan: Spasi putar, Return kembali ke awal, C tambah cue, 1–9 lompat ke cue, L ulangi bagian, M klik, V suara cue, T ketuk tempo, [ dan ] ubah tempo, = dan - perbesar atau perkecil, 0 seluruh lagu, G garis ketukan, R tambah cue dan rekam suaranya, ⌥-klik trek untuk membuat klip nada, atau trek metronom untuk tempo baru dari bar itu. Di tab: klik senar, ketik fret, Esc selesai.",
                             "Shortcuts: Space plays, Return goes back to the start, C adds a cue, 1–9 jump to a cue, L loops the section, M toggles the click, V toggles the cue voice, T taps the tempo, [ and ] change speed, = and - zoom in and out, 0 shows the whole song, G toggles the grid, R adds a cue and records its voice, ⌥-click a track for a tone clip, or the metronome track for a new tempo from that bar. In the tab: click a string, type the fret, Esc lets go."))
                    .font(.callout).foregroundStyle(.secondary)
            }
            .padding(28)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(maxWidth: .infinity)
    }
}

/// View, beat, chord and output settings beside the tracks.
struct SidebarView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                ViewControls()
                if !model.preview {
                    Divider()
                    PracticeView()
                    Divider()
                    KeyView()
                    Divider()
                    GuitarPartsView()
                    KickView()
                    Divider()
                    FixBeatView()
                    Divider()
                    FixChordView(pulse: model.pulse)
                }
                Divider()
                OutputsView()
            }
            .padding(16)
        }
        .frame(width: 300)
        .background(Color(nsColor: .windowBackgroundColor))
    }
}

// MARK: - Tracks

struct BoardView: View {
    @EnvironmentObject private var model: AppModel
    let pulse: Pulse

    @State private var width: CGFloat = 1
    @State private var pinch: (zoom: Double, time: Double)?

    var body: some View {
        let window = model.window
        VStack(spacing: 0) {
            track(height: 64) { CueControls() } content: { CueRail(pulse: pulse, window: window) }
            Divider()
            track(height: 64, tempo: true) { ClickControls() } content: {
                BeatRuler(line: model.shownLine, window: window)
                    .overlay { if let point = model.tempoPoint { TempoPointMarker(point: point, window: window) } }
            }
            if let point = model.tempoPoint {
                TempoPointBar(point: point, window: window) // on a line of its own, like a tone clip's
            }
            ForEach(Source.lanes.filter { ($0 != .kick || model.showsKick) && ($0 != .lead || model.showsLead) }) { stem in
                Divider()
                track(height: 72, stem: stem) { StemControls(stem: stem) } content: {
                    WaveView(peaks: peaks(stem), seconds: seconds, window: window, top: top, color: stem.color)
                        .opacity(model.isHeard(stem) ? 1 : 0.22)
                        .overlay(alignment: .leading) {
                            if stem == .kick && model.song?.kick != true {
                                Text(model.kickWaiting).font(.callout).foregroundStyle(.secondary).padding(.leading, 12)
                            } else if stem == .lead && model.song?.lead != true {
                                Text(model.leadWaiting).font(.callout).foregroundStyle(.secondary).padding(.leading, 12)
                            }
                        }
                        .overlay {
                            if let clip = model.clip, clip.stem == stem { ClipBlock(clip: clip, window: window) }
                        }
                }
                if let clip = model.clip, clip.stem == stem {
                    ClipBar(clip: clip, window: window) // on a line of its own, so nothing in it is cut off
                }
            }
        }
        .background(Color(nsColor: .controlBackgroundColor))
        .overlay(alignment: .leading) {
            if model.gridOn {
                BeatGrid(line: model.shownLine, window: window).padding(.leading, controlWidth)
            }
        }
        .overlay(alignment: .leading) {
            if model.preview {
                NotReady(cells: model.readyCells, cell: model.cellSeconds, window: window).padding(.leading, controlWidth)
            }
        }
        .overlay(alignment: .leading) {
            PlayheadLine(playhead: model.playhead, window: window).padding(.leading, controlWidth)
        }
        .overlay(Rectangle().stroke(Color(nsColor: .separatorColor)))
        .background(GeometryReader { box in
            Color.clear
                .onAppear { width = box.size.width - controlWidth }
                .onChange(of: box.size.width) { _, new in width = new - controlWidth }
        })
        .simultaneousGesture(MagnifyGesture()
            .onChanged { value in
                // Pinching zooms around the spot between the fingers.
                let start = pinch ?? (model.zoom, window.time(Double(value.startLocation.x - controlWidth), Double(width)))
                pinch = start
                model.zoom(to: start.zoom * value.magnification, around: start.time)
            }
            .onEnded { _ in pinch = nil })
    }

    private var seconds: Double { max(model.song?.seconds ?? 1, 0.1) }
    private var top: Double { max(0.05, model.song?.peaks.compactMap { $0.max() }.max() ?? 1) }

    /// The detailed waveform once it has loaded; the overview until then.
    private func peaks(_ stem: Source) -> [Double] {
        if let all = model.wave?.peaks, all.indices.contains(stem.rawValue) { return all[stem.rawValue] }
        guard let all = model.song?.peaks, all.indices.contains(stem.rawValue) else { return [] }
        return all[stem.rawValue]
    }

    private func track<Controls: View, Content: View>(
        height: CGFloat, stem: Source? = nil, tempo: Bool = false,
        @ViewBuilder controls: () -> Controls, @ViewBuilder content: () -> Content
    ) -> some View {
        HStack(spacing: 0) {
            controls().padding(.horizontal, 12).frame(width: controlWidth)
            content().frame(maxWidth: .infinity).contentShape(Rectangle()).modifier(SeekByClick(stem: stem, tempo: tempo))
        }
        .frame(height: height)
    }
}

/// Clicking a track moves the song there; dragging a zoomed-in track moves the view along.
/// Option-clicking a stem's track makes a tone clip there, and the metronome's a new tempo from the bar there.
private struct SeekByClick: ViewModifier {
    @EnvironmentObject private var model: AppModel
    var stem: Source? = nil
    var tempo = false
    @State private var width: CGFloat = 1
    @State private var dragFrom: Double?

    func body(content: Content) -> some View {
        content
            .background(GeometryReader { box in
                Color.clear
                    .onAppear { width = box.size.width }
                    .onChange(of: box.size.width) { _, new in width = new }
            })
            .onTapGesture { place in
                let time = model.window.time(Double(place.x), Double(width))
                if NSEvent.modifierFlags.contains(.option), let stem {
                    model.makeClip(on: stem, at: time)
                } else if NSEvent.modifierFlags.contains(.option), tempo {
                    model.makeTempoPoint(at: time)
                } else {
                    model.seek(time)
                }
            }
            .gesture(DragGesture(minimumDistance: 4)
                .onChanged { drag in
                    guard model.zoom > 1 else { return }
                    let start = dragFrom ?? model.viewStart
                    dragFrom = start
                    NSCursor.closedHand.set()
                    model.pan(to: start - Double(drag.translation.width) / Double(max(width, 1)) * model.window.span)
                }
                .onEnded { _ in
                    if dragFrom != nil { NSCursor.arrow.set() }
                    dragFrom = nil
                })
    }
}

/// The bars the new tempo is for, on the metronome track, as a tone clip is shown on its track: drag an edge
/// to move its first or last bar, or the middle to move it all; each lands on a bar line.
struct TempoPointMarker: View {
    @EnvironmentObject private var model: AppModel
    let point: AppModel.TempoPoint
    let window: TimeWindow
    @State private var before: AppModel.TempoPoint?

    var body: some View {
        GeometryReader { box in
            let width = Double(box.size.width)
            let left = window.x(point.t, width), right = window.x(model.barTime(point.until + 1), width)
            let perPoint = window.span / max(width, 1)
            ZStack(alignment: .topLeading) {
                RoundedRectangle(cornerRadius: 4)
                    .fill(Color.accentColor.opacity(0.18))
                    .overlay(RoundedRectangle(cornerRadius: 4).stroke(Color.accentColor, lineWidth: 1.5))
                    .contentShape(Rectangle())
                    .gesture(drag { start, moved in model.moveTempoPoint(to: start.t + moved * perPoint, from: start) })
                HStack(spacing: 0) {
                    edge.gesture(drag { start, moved in model.moveTempoPoint(start: start.t + moved * perPoint) })
                    Spacer(minLength: 0)
                    edge.gesture(drag { start, moved in
                        model.moveTempoPoint(end: model.barTime(start.until + 1) + moved * perPoint)
                    })
                }
            }
            .frame(width: max(12, right - left), height: box.size.height)
            .offset(x: left)
        }
        .clipped()
    }

    /// A handle at one end of the stretch.
    private var edge: some View {
        Rectangle()
            .fill(Color.accentColor.opacity(0.001))
            .frame(width: 8)
            .contentShape(Rectangle())
            .onHover { inside in if inside { NSCursor.resizeLeftRight.push() } else { NSCursor.pop() } }
    }

    /// A drag that reports the stretch as it was when the drag began, and how far it has gone, in points.
    private func drag(_ change: @escaping (AppModel.TempoPoint, Double) -> Void) -> some Gesture {
        DragGesture(minimumDistance: 2, coordinateSpace: .global) // the block moves as it is dragged: measure from the window
            .onChanged { motion in
                let start = before ?? point
                before = start
                change(start, Double(motion.translation.width))
            }
            .onEnded { _ in before = nil }
    }
}

/// The new tempo, from its bar to the last bar it runs to, on a line under the metronome track:
/// Return or the check mark sets it (as Set tempo in Fix the beat does), Esc or the cross leaves it.
struct TempoPointBar: View {
    @EnvironmentObject private var model: AppModel
    let point: AppModel.TempoPoint
    let window: TimeWindow
    @State private var size = CGSize(width: 320, height: 0)

    var body: some View {
        HStack(spacing: 0) {
            Color.clear.frame(width: controlWidth)
            GeometryReader { box in
                let width = Double(box.size.width)
                let left = min(max(0, window.x(point.t, width)), max(0, width - Double(size.width)))
                bar
                    .fixedSize()
                    .background(GeometryReader { me in Color.clear.onAppear { size = me.size } })
                    .offset(x: left, y: 3)
            }
        }
        .frame(height: 30)
    }

    private var bar: some View {
        HStack(spacing: 6) {
            Text(model.t("Dari bar \(point.bar)", "From bar \(point.bar)")).foregroundStyle(.secondary)
            Text("♩").foregroundStyle(.secondary)
            number(\.bpm, width: 46)
            Text(model.t("sampai bar", "to bar")).foregroundStyle(.secondary)
            number(\.until, width: 46)
            FitNote(from: point.bar, to: point.until, bpm: point.bpm)
            Button { model.applyTempoPoint() } label: { Image(systemName: "checkmark") }
                .help(model.t("Atur tempo bar-bar ini (Return)", "Set the tempo of these bars (Return)"))
            Button { model.removeTempoPoint() } label: { Image(systemName: "xmark") }
                .help(model.t("Batal (Esc)", "Cancel (Esc)"))
        }
        .controlSize(.small)
    }

    /// A number taken at each keystroke, not only at Return, so the grid follows the typing.
    private func number(_ field: WritableKeyPath<AppModel.TempoPoint, Int>, width: CGFloat) -> some View {
        TextField("", text: Binding(get: { model.tempoPoint.map { String($0[keyPath: field]) } ?? "" },
                                    set: { text in
                                        if let value = Int(text.filter(\.isNumber)) { model.tempoPoint?[keyPath: field] = value }
                                    }))
            .textFieldStyle(.roundedBorder).multilineTextAlignment(.trailing).frame(width: width)
            .onSubmit { model.applyTempoPoint() }
            .onExitCommand { model.removeTempoPoint() }
    }
}

/// When the tempo asked for does not fit the bars (the band takes a set time over them, and Set tempo keeps
/// the grid on the music), the tempo they will get instead.
struct FitNote: View {
    @EnvironmentObject private var model: AppModel
    let from: Int
    let to: Int
    let bpm: Int

    var body: some View {
        if let fitted = model.fittedTempo(from: from, to: to, bpm: bpm), Int(fitted.rounded()) != bpm {
            Text(model.t("→ jadi ♩\(Int(fitted.rounded()))", "→ fits as ♩\(Int(fitted.rounded()))"))
                .foregroundStyle(.orange)
                .help(model.t("Band memainkan bar-bar ini pada ♩\(String(format: "%.1f", fitted)); grid tetap mengikuti musik.",
                              "The band plays these bars at ♩\(String(format: "%.1f", fitted)); the grid stays on the music."))
        }
    }
}

/// The tone clip's length and buttons, on a line under its track, starting below the clip.
struct ClipBar: View {
    @EnvironmentObject private var model: AppModel
    let clip: AppModel.Clip
    let window: TimeWindow
    @State private var size = CGSize(width: 260, height: 0)

    var body: some View {
        HStack(spacing: 0) {
            Color.clear.frame(width: controlWidth)
            GeometryReader { box in
                let width = Double(box.size.width)
                let left = min(max(0, window.x(clip.start, width)), max(0, width - Double(size.width)))
                bar
                    .fixedSize()
                    .background(GeometryReader { me in Color.clear.onAppear { size = me.size } })
                    .offset(x: left, y: 3)
            }
        }
        .frame(height: 30)
    }

    private var bar: some View {
        HStack(spacing: 10) {
            Text(String(format: "%.1f s", clip.length)).monospacedDigit().foregroundStyle(.secondary)
            Button { model.toggleClipPreview() } label: { Image(systemName: model.previewingClip ? "stop.fill" : "play.fill") }
            .help(model.t("Dengarkan klip ini saja (Spasi)", "Hear this clip alone (Space)"))
            DragToSearch()
            Button { model.removeClip() } label: { Image(systemName: "xmark") }
                .help(model.t("Hapus klip (Esc)", "Remove the clip (Esc)"))
        }
        .controlSize(.small)
    }
}

/// The tone clip, to drag onto Audio in TONE3000's search box: it searches for the amp captures that sound
/// most like it. Faint until the clip's file is written, a moment after the clip last changed.
struct DragToSearch: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        Label(model.t("Seret ke TONE3000", "Drag to TONE3000"), systemImage: "hand.point.up.left")
            .padding(.horizontal, 8).padding(.vertical, 3)
            .background(RoundedRectangle(cornerRadius: 5).stroke(Color.secondary.opacity(0.6)))
            .opacity(model.clipFile == nil ? 0.4 : 1)
            .onDrag { model.clipFile.flatMap { NSItemProvider(contentsOf: $0) } ?? NSItemProvider() }
            .help(model.t("Seret klip ini ke Audio di kotak pencarian TONE3000 untuk mencari capture amp yang paling mirip",
                          "Drag this clip onto Audio in TONE3000's search box to find the amp captures that sound most like it"))
    }
}

/// A tone clip on its track: drag it to move it, drag an edge to make it 5 to 20 seconds long.
struct ClipBlock: View {
    @EnvironmentObject private var model: AppModel
    let clip: AppModel.Clip
    let window: TimeWindow
    @State private var before: AppModel.Clip?

    var body: some View {
        GeometryReader { box in
            let width = Double(box.size.width)
            let left = window.x(clip.start, width), right = window.x(clip.end, width)
            let perPoint = window.span / max(width, 1)
            ZStack(alignment: .topLeading) {
                RoundedRectangle(cornerRadius: 4)
                    .fill(Color.accentColor.opacity(model.previewingClip ? 0.3 : 0.18))
                    .overlay(RoundedRectangle(cornerRadius: 4).stroke(Color.accentColor, lineWidth: 1.5))
                    .contentShape(Rectangle())
                    .gesture(drag { start, moved in model.moveClip(to: start.start + moved * perPoint) })
                HStack(spacing: 0) {
                    edge.gesture(drag { start, moved in model.resizeClip(start: start.start + moved * perPoint) })
                    Spacer(minLength: 0)
                    edge.gesture(drag { start, moved in model.resizeClip(end: start.end + moved * perPoint) })
                }
            }
            .frame(width: max(12, right - left), height: box.size.height)
            .offset(x: left)
        }
        .clipped()
    }

    /// A handle at one end of the clip.
    private var edge: some View {
        Rectangle()
            .fill(Color.accentColor.opacity(0.001))
            .frame(width: 8)
            .contentShape(Rectangle())
            .onHover { inside in if inside { NSCursor.resizeLeftRight.push() } else { NSCursor.pop() } }
    }

    /// A drag that reports the clip as it was when the drag began, and how far it has gone, in points.
    private func drag(_ change: @escaping (AppModel.Clip, Double) -> Void) -> some Gesture {
        DragGesture(minimumDistance: 2, coordinateSpace: .global) // the block moves as it is dragged: measure from the window
            .onChanged { motion in
                let start = before ?? clip
                before = start
                change(start, Double(motion.translation.width))
            }
            .onEnded { _ in before = nil }
    }
}

/// Zoom, where the zoomed-in view is, and the beat grid switch.
struct ViewControls: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        SideSection(title: model.t("Tampilan", "View"), detail: zoomText) {
            HStack(spacing: 8) {
                Button { model.zoom(by: 0.5) } label: { Image(systemName: "minus.magnifyingglass").frame(maxWidth: .infinity) }
                    .disabled(model.zoom <= 1)
                    .help(model.t("Perkecil (-)", "Zoom out (-)"))
                Button { model.zoom(by: 2) } label: { Image(systemName: "plus.magnifyingglass").frame(maxWidth: .infinity) }
                    .disabled(model.zoom >= model.maxZoom)
                    .help(model.t("Perbesar (=)", "Zoom in (=)"))
                SideButton(model.t("Seluruh lagu", "Whole song")) { model.zoomToFit() }
                    .disabled(model.zoom <= 1)
                    .help(model.t("Tampilkan seluruh lagu (0)", "Show the whole song (0)"))
            }
            Slider(value: Binding(get: { model.viewStart }, set: { model.pan(to: $0) }),
                   in: 0...max(0.001, (model.song?.seconds ?? 1) - model.window.span))
                .disabled(model.zoom <= 1)
                .help(model.t("Geser tampilan, atau seret di trek", "Move along the song, or drag on the tracks"))
            Toggle(model.t("Garis ketukan", "Beat grid"), isOn: $model.gridOn)
                .help(model.t("Garis bar dan ketukan dari tempo lagu (G)", "Bar and beat lines from the song's tempo (G)"))
        }
    }

    private var zoomText: String {
        let level = model.zoom
        return level < 10 ? String(format: "%.1f×", level) : "\(Int(level.rounded()))×"
    }
}

/// Bar and beat lines over the tracks, from the detected beats.
struct BeatGrid: View {
    let line: Line
    let window: TimeWindow

    var body: some View {
        Canvas { context, size in
            var bars = Path()
            var beats = Path()
            for mark in gridMarks(line, window, width: Double(size.width), spacing: 6) {
                let box = CGRect(x: mark.x, y: 0, width: 1, height: Double(size.height))
                if mark.bar != nil { bars.addRect(box) } else { beats.addRect(box) }
            }
            context.fill(bars, with: .color(.primary.opacity(0.28)))
            context.fill(beats, with: .color(.primary.opacity(0.12)))
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// Hatches the parts of the song that are not split yet.
struct NotReady: View {
    let cells: [Bool]
    let cell: Double
    let window: TimeWindow

    var body: some View {
        Canvas { context, size in
            for (index, ready) in cells.enumerated() where !ready {
                let x = max(0, window.x(Double(index) * cell, Double(size.width)))
                let width = min(window.x(Double(index + 1) * cell, Double(size.width)), Double(size.width)) - x
                guard width > 0 else { continue }
                let box = CGRect(x: x, y: 0, width: width, height: Double(size.height))
                context.fill(Path(box), with: .color(Color(nsColor: .windowBackgroundColor).opacity(0.75)))
                var lines = Path()
                for step in stride(from: -Double(size.height), to: width, by: 9) {
                    lines.move(to: CGPoint(x: x + step, y: Double(size.height)))
                    lines.addLine(to: CGPoint(x: x + step + Double(size.height), y: 0))
                }
                var cellLayer = context // a copy, so the clip stays inside this cell
                cellLayer.clip(to: Path(box))
                cellLayer.stroke(lines, with: .color(.secondary.opacity(0.25)), lineWidth: 1)
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

struct PlayheadLine: View {
    @ObservedObject var playhead: Playhead
    let window: TimeWindow

    var body: some View {
        GeometryReader { box in
            let x = window.x(playhead.time, Double(box.size.width))
            if x >= 0 && x <= Double(box.size.width) {
                Rectangle()
                    .fill(Color.primary)
                    .frame(width: 1.5)
                    .offset(x: min(box.size.width - 1.5, CGFloat(x)))
            }
        }
        .allowsHitTesting(false)
    }
}

struct WaveView: View {
    /// Peaks spread evenly over the whole song, `seconds` long.
    let peaks: [Double]
    let seconds: Double
    let window: TimeWindow
    let top: Double
    let color: Color

    var body: some View {
        Canvas { context, size in
            guard !peaks.isEmpty else { return }
            var bars = Path()
            let width = Double(size.width)
            let middle = Double(size.height) / 2
            let perSecond = Double(peaks.count) / seconds
            for x in stride(from: 0.0, to: width, by: 3) {
                let from = window.time(x, width) * perSecond
                let to = window.time(x + 3, width) * perSecond
                guard to > 0, from < Double(peaks.count) else { continue }
                let first = min(peaks.count - 1, max(0, Int(from)))
                let last = max(first, min(peaks.count - 1, Int(to.rounded(.up)) - 1))
                let peak = peaks[first...last].max() ?? 0
                let half = max(0.6, peak / top * middle * 0.92)
                bars.addRect(CGRect(x: x, y: middle - half, width: 2, height: half * 2))
            }
            context.fill(bars, with: .color(color))
        }
        .accessibilityHidden(true)
    }
}

struct BeatRuler: View {
    let line: Line
    let window: TimeWindow

    var body: some View {
        Canvas { context, size in
            let width = Double(size.width)
            let height = Double(size.height)
            let marks = gridMarks(line, window, width: width, spacing: 4)
            var bars = Path()
            var ticks = Path()
            var lastLabel = -Double.infinity
            for mark in marks {
                if let bar = mark.bar {
                    bars.addRect(CGRect(x: mark.x, y: height * 0.28, width: 1.5, height: height * 0.44))
                    // Bar numbers once there is room for them.
                    if bar >= 1 && mark.x - lastLabel >= 28 && mark.x + 3 < width {
                        context.draw(Text("\(bar)").font(.caption2).foregroundColor(.secondary),
                                     at: CGPoint(x: mark.x + 3, y: 2), anchor: .topLeading)
                        lastLabel = mark.x
                    }
                } else {
                    ticks.addRect(CGRect(x: mark.x, y: height * 0.42, width: 1, height: height * 0.16))
                }
            }
            context.fill(bars, with: .color(.primary))
            context.fill(ticks, with: .color(.secondary))
            // Tempo marks where the tempo changes, as in a score, once there is room for them.
            var lastTempo = -Double.infinity
            for mark in line.tempos {
                let x = window.x(mark.t, width)
                guard x >= -40, x < width, x - lastTempo >= 44 else { continue }
                context.draw(Text("♩\(Int(mark.bpm.rounded()))").font(.caption2).foregroundColor(.secondary),
                             at: CGPoint(x: max(0, x) + 3, y: height - 2), anchor: .bottomLeading)
                lastTempo = x
            }
        }
        .accessibilityHidden(true)
    }
}

struct CueRail: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var pulse: Pulse
    let window: TimeWindow

    var body: some View {
        GeometryReader { box in
            let seconds = max(model.song?.seconds ?? 1, 0.1)
            let width = Double(box.size.width)
            ZStack(alignment: .topLeading) {
                ForEach(Array(model.line.cues.enumerated()), id: \.offset) { index, cue in
                    let end = index + 1 < model.line.cues.count ? model.line.cues[index + 1].t : seconds
                    if end > window.start && cue.t < window.end {
                        // A section that began off screen keeps its name at the left edge.
                        let left = max(0, window.x(cue.t, width))
                        let right = min(width, window.x(end, width))
                        flag(index, cue, width: CGFloat(max(2, right - left)), height: box.size.height,
                             starts: cue.t >= window.start)
                            .offset(x: CGFloat(left))
                    }
                }
                if let loop = model.loop, loop.upperBound > window.start, loop.lowerBound < window.end {
                    let left = max(0, window.x(loop.lowerBound, width))
                    Rectangle().fill(Color.accentColor)
                        .frame(width: CGFloat(min(width, window.x(loop.upperBound, width)) - left), height: 5)
                        .offset(x: CGFloat(left), y: box.size.height - 5)
                        .allowsHitTesting(false)
                }
            }
        }
        .clipped()
    }

    private func flag(_ index: Int, _ cue: Cue, width: CGFloat, height: CGFloat, starts: Bool) -> some View {
        Button { model.jump(index) } label: {
            HStack(spacing: 5) {
                Rectangle().fill(starts ? Color.primary : Color.clear).frame(width: 2)
                Text("\(index + 1) \(cue.name)").font(.callout.weight(.semibold)).lineLimit(1)
                Spacer(minLength: 0)
            }
            .frame(width: width, height: height, alignment: .leading)
            .background(pulse.cue == index ? Color.accentColor.opacity(0.18) : Color.clear)
            .contentShape(Rectangle())
            .clipped()
        }
        .buttonStyle(.plain)
        .help(cue.name)
    }
}

// MARK: - Controls

/// A small button that stays lit while its setting is on.
struct Switch: View {
    let title: String
    let on: Bool
    var tint = Color.accentColor
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.callout)
                .padding(.horizontal, 8)
                .padding(.vertical, 2)
                .foregroundStyle(on ? Color.white : Color.primary)
                .background(RoundedRectangle(cornerRadius: 4).fill(on ? tint : Color.clear))
                .overlay(RoundedRectangle(cornerRadius: 4).stroke(on ? tint : Color.secondary.opacity(0.5)))
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

struct LevelRow: View {
    @EnvironmentObject private var model: AppModel
    let source: Source

    var body: some View {
        HStack(spacing: 8) {
            Slider(value: Binding(get: { model.levels[source] ?? 1 }, set: { model.setLevel(source, $0) }), in: 0...1.5)
                .controlSize(.small)
                .tint(source.isStem ? source.color : .accentColor)
                .accessibilityLabel(model.t("Volume", "Volume") + ": " + model.name(source))
            RoutePicker(source: source)
        }
    }
}

struct RoutePicker: View {
    @EnvironmentObject private var model: AppModel
    let source: Source

    var body: some View {
        Picker("", selection: Binding(get: { model.route(of: source) }, set: { model.setRoute(source, $0) })) {
            ForEach(choices, id: \.self) { route in
                Text(label(route)).tag(route)
            }
        }
        .labelsHidden()
        .controlSize(.small)
        .frame(width: 88)
        .overlay(RoundedRectangle(cornerRadius: 5).stroke(Color.red, lineWidth: model.isLost(source) ? 2 : 0))
        .accessibilityLabel(model.t("Output", "Output") + ": " + model.name(source))
    }

    private var choices: [[Int]] {
        let used = Source.allCases.compactMap { model.route(of: $0).max() }.max() ?? 2
        let most = max(2, model.outputs, used)
        var all: [[Int]] = stride(from: 1, to: most, by: 2).map { [$0, $0 + 1] }
        all += (1...most).map { [$0] }
        let current = model.route(of: source)
        if !all.contains(current) { all.append(current) }
        return all
    }

    private func label(_ route: [Int]) -> String {
        let text = route.map(String.init).joined(separator: "–")
        return model.outputs > 0 && (route.max() ?? 0) > model.outputs ? text + " ×" : text
    }
}

struct StemControls: View {
    @EnvironmentObject private var model: AppModel
    let stem: Source

    var body: some View {
        VStack(spacing: 6) {
            HStack(spacing: 6) {
                Text(model.name(stem)).font(.headline).foregroundStyle(stem.color)
                Spacer()
                Switch(title: model.t("Bisukan", "Mute"), on: model.muted.contains(stem), tint: stem.color) { model.toggleMute(stem) }
                Switch(title: "Solo", on: model.soloed.contains(stem), tint: stem.color) { model.toggleSolo(stem) }
            }
            LevelRow(source: stem)
        }
        // Until the kick or lead is apart, it takes the drums' or guitar's settings when it arrives;
        // set nothing here before.
        .disabled((stem == .kick && model.song?.kick != true) || (stem == .lead && model.song?.lead != true))
    }
}

struct CueControls: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(spacing: 6) {
            HStack(spacing: 6) {
                Text(model.name(.cue)).font(.headline)
                Spacer()
                Switch(title: model.t("Tambah", "Add"), on: false) { model.addCue() }
                Switch(title: model.recordingCue == nil ? model.t("Rekam", "Rec") : model.t("Stop", "Stop"),
                       on: model.recordingCue != nil, tint: .red) { model.addCueAndRecord() }
                    .help(model.t("Tambah cue di sini dan rekam suaranya (R)", "Add a cue here and record its voice (R)"))
                Switch(title: model.t("Ulangi", "Loop"), on: model.loop != nil) { model.toggleLoop() }
                Switch(title: model.t("Suara", "Voice"), on: model.voiceOn) { model.toggleVoice() }
            }
            .disabled(model.preview)
            LevelRow(source: .cue)
        }
    }
}

struct ClickControls: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(spacing: 6) {
            HStack(spacing: 6) {
                Text(model.name(.click)).font(.headline)
                Spacer()
                Switch(title: model.t("Klik", "Click"), on: model.clickOn) { model.toggleClick() }
                Switch(title: model.t("Hitungan", "Count-in"), on: model.countIn) { model.countIn.toggle() }
            }
            .disabled(model.line.beats.isEmpty || model.preview)
            LevelRow(source: .click)
        }
    }
}

/// Play and pause, at the left of the toolbar.
struct PlayButton: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var pulse: Pulse

    var body: some View {
        Button { model.togglePlay() } label: {
            Label(pulse.playing ? model.t("Jeda", "Pause") : model.t("Putar", "Play"),
                  systemImage: pulse.playing ? "pause.fill" : "play.fill")
                .labelStyle(.titleAndIcon)
                .frame(minWidth: 72)
        }
        .buttonStyle(.borderedProminent)
        .help(model.t("Putar atau jeda (Spasi)", "Play or pause (Space)"))
    }
}

/// Time, beat lights and bar, in the middle of the toolbar.
struct PlaceView: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var playhead: Playhead
    @ObservedObject var pulse: Pulse

    var body: some View {
        HStack(spacing: 12) {
            Text("\(clockText(playhead.time)) / \(clockText(model.song?.seconds ?? 0))").monospacedDigit()
            lights
            Text(place).foregroundStyle(.secondary).monospacedDigit().frame(minWidth: 118, alignment: .leading)
            if pulse.waiting && pulse.playing {
                Image(systemName: "hourglass").foregroundStyle(.secondary)
                    .help(model.t("Menunggu bagian ini diStemSplitterZ", "Waiting for this part to be split"))
            }
        }
    }

    private var step: Int { pulse.beat - model.line.downbeat }

    private var lights: some View {
        let perBar = max(1, model.line.perBar)
        let lit = pulse.count > 0 ? pulse.count - 1 : pulse.beat < 0 ? -1 : ((step % perBar) + perBar) % perBar
        return HStack(spacing: 5) {
            ForEach(0..<(model.line.beats.isEmpty ? 0 : perBar), id: \.self) { index in
                RoundedRectangle(cornerRadius: index == 0 ? 2 : 6)
                    .fill(index == lit ? Color.primary : Color.clear)
                    .overlay(RoundedRectangle(cornerRadius: index == 0 ? 2 : 6).stroke(Color.primary, lineWidth: 1.5))
                    .frame(width: 11, height: 11)
            }
        }
        .accessibilityHidden(true)
    }

    private var place: String {
        if pulse.count > 0 { return model.t("Hitungan", "Count") + " \(pulse.count)" }
        guard !model.line.beats.isEmpty, step >= 0 else { return "" }
        let bar = "Bar \(step / max(1, model.line.perBar) + 1)"
        guard let bpm = tempo(at: playhead.time + AppModel.edge, model.line) else { return bar }
        return bar + " · ♩ \(Int(bpm.rounded()))"
    }
}

struct PracticeView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        SideSection(title: model.t("Tempo dan nada", "Speed and key")) {
            stepper(model.t("Tempo", "Speed"), "\(model.wanted.speed)%", width: 48,
                    less: model.wanted.speed > 50, more: model.wanted.speed < 125) { change in
                model.want(speed: model.wanted.speed + change * 5)
            }
            .help(model.t("[ dan ] mengubah tempo", "[ and ] change the speed"))
            stepper(model.t("Nada", "Key"), keyText, width: 112,
                    less: model.wanted.key > -6, more: model.wanted.key < 6) { change in
                model.want(key: model.wanted.key + change)
            }
            if model.wanted != Practice() {
                SideButton(model.t("Kembali normal", "Back to normal")) { model.want(speed: 100, key: 0) }
            }
        }
    }

    private var keyText: String {
        let shift = model.wanted.key == 0 ? "" : String(format: "%+d", model.wanted.key)
        // The letter is the key being heard; while a new one is prepared, only the shift changes.
        guard !model.line.keyLetter.isEmpty, model.wanted.key == model.practice.key else { return shift.isEmpty ? "0" : shift }
        let mode = model.line.keyMode == "minor" ? "minor" : model.t("mayor", "major")
        return "\(model.line.keyLetter) \(mode)" + (shift.isEmpty ? "" : " (\(shift))")
    }

    private func stepper(_ title: String, _ value: String, width: CGFloat, less: Bool, more: Bool,
                         change: @escaping (Int) -> Void) -> some View {
        HStack(spacing: 8) {
            Text(title)
            Spacer(minLength: 4)
            Button { change(-1) } label: { Image(systemName: "minus") }
                .disabled(!less)
                .accessibilityLabel(title + " −")
            Text(value).monospacedDigit().frame(minWidth: width)
            Button { change(1) } label: { Image(systemName: "plus") }
                .disabled(!more)
                .accessibilityLabel(title + " +")
        }
    }
}

/// The song's key: its root and scale, the pentatonic to solo with, the relative key, and where the root is
/// on the neck in standard tuning; in the key being practised. Set by hand where the chords got it wrong.
struct KeyView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        let scale = model.line.scale
        SideSection(title: model.t("Nada dasar dan tangga nada", "Key and scale"), detail: scale.map(name) ?? "") {
            if let scale {
                row(model.t("Tangga nada", "Scale"), scale.notes.joined(separator: " "))
                row(model.t("Pentatonik", "Pentatonic"), scale.pentatonic.joined(separator: " "))
                row(model.t("Relatif", "Relative"), "\(scale.relative) \(modeName(scale.relativeMode))"
                    + model.t(" (nada sama)", " (same notes)"))
                row(model.t("Nada dasar", "Root"), model.t("senar E rendah \(fret(scale.lowE)), senar A \(fret(scale.aString))",
                                                         "low E string \(fret(scale.lowE)), A string \(fret(scale.aString))"))
                row(model.t("Kotak 1", "Box 1"), model.t("pentatonik minor mulai \(fret(scale.box))",
                                                         "minor pentatonic starts at \(fret(scale.box))"))
            } else {
                Text(model.t("Nada dasar lagu ini belum ditemukan.", "This song's key hasn't been found."))
                    .font(.callout).foregroundStyle(.secondary)
            }
            HStack(spacing: 8) {
                Text(model.t("Ganti", "Change")).foregroundStyle(.secondary)
                Picker("", selection: Binding(get: { scale?.root ?? -1 }, set: { set(root: $0, mode: scale?.mode ?? "major") })) {
                    if scale == nil { Text("–").tag(-1) }
                    ForEach(Array(model.line.letters.enumerated()), id: \.offset) { index, letter in Text(letter).tag(index) }
                }
                .labelsHidden().frame(width: 72)
                Picker("", selection: Binding(get: { scale?.mode ?? "major" }, set: { set(root: scale?.root ?? 0, mode: $0) })) {
                    Text(modeName("major")).tag("major")
                    Text(modeName("minor")).tag("minor")
                }
                .labelsHidden()
            }
            .disabled(model.wanted.key != model.practice.key) // while a new key is prepared, the letters are the old one's
        }
    }

    private func set(root: Int, mode: String) {
        guard root >= 0 else { return }
        model.edit("set_key", ["root": root, "mode": mode])
    }

    private func name(_ scale: Scale) -> String { "\(scale.notes[0]) \(modeName(scale.mode))" }

    private func modeName(_ mode: String) -> String { mode == "minor" ? "minor" : model.t("mayor", "major") }

    private func fret(_ fret: Int) -> String {
        fret == 0 ? model.t("lepas (atau fret 12)", "open (or fret 12)") : model.t("fret \(fret)", "fret \(fret)")
    }

    private func row(_ title: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(title).foregroundStyle(.secondary).frame(width: 78, alignment: .leading)
            Text(value).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
        }
        .font(.callout)
    }
}

struct LostView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        let lost = Source.allCases.filter { model.isLost($0) }
        if !lost.isEmpty { Warning(text(lost)) }
    }

    private func text(_ lost: [Source]) -> String {
        let names = lost.map { model.name($0) }.joined(separator: ", ")
        var parts = [model.t("Output untuk \(names) tidak tersambung.", "The output for \(names) isn't connected.")]
        if lost.contains(where: { !$0.isStem }) {
            parts.append(model.t("Cue dan metronom dibisukan agar tidak terdengar penonton.",
                                 "Cues and metronome are silent, so the audience won't hear them."))
        }
        if lost.contains(where: { $0.isStem }) {
            parts.append(model.t("Stem diputar lewat 1–2.", "Stems play on 1–2."))
        }
        return parts.joined(separator: " ")
    }
}
