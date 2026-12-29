import SwiftUI

/// A stem's tab, eight bars a page on the song's own bars, below the chords. A transcribed draft to
/// correct: click a string at a 16th and type the fret. Until a stem has a tab, only a slim bar shows:
/// transcribe it, or find a tab online.
struct TabSheet: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openWindow) private var openWindow
    @ObservedObject var pulse: Pulse
    @State private var deleting = false

    var body: some View {
        let perBar = max(1, model.line.perBar)
        let page = max(0, bar(perBar)) / 8
        let made = model.tabs[model.tabStem] != nil
        VStack(alignment: .leading, spacing: 0) {
            header(page: page, perBar: perBar, made: made)
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
            if made {
                Divider()
                VStack(spacing: 0) {
                    TabRow(firstBar: page * 8, pulse: pulse)
                    TabRow(firstBar: page * 8 + 4, pulse: pulse)
                }
                .padding(.vertical, 6)
            }
            Text(hint).font(.caption).foregroundStyle(.secondary)
                .padding(.horizontal, 14)
                .padding(.bottom, 10)
        }
        .background(Color(nsColor: .controlBackgroundColor))
        .overlay(Rectangle().stroke(Color(nsColor: .separatorColor)))
    }

    /// The bar on show: where the selection is while editing, otherwise where the song is.
    private func bar(_ perBar: Int) -> Int {
        if let pick = model.tabPick, !pulse.playing {
            return Int(((Double(pick.slot) / 4 - Double(model.line.downbeat)) / Double(perBar)).rounded(.down))
        }
        return pulse.beat < model.line.downbeat ? 0 : (pulse.beat - model.line.downbeat) / perBar
    }

    private func header(page: Int, perBar: Int, made: Bool) -> some View {
        HStack(spacing: 12) {
            Text("Tab").font(.headline)
            Picker("", selection: Binding(get: { model.tabStem }, set: { model.showTab($0) })) {
                ForEach(model.tabStems, id: \.self) { stem in Text(stemName(stem)).tag(stem) }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .fixedSize()
            Picker("", selection: Binding(get: { model.shownTuning }, set: { model.chooseTuning($0) })) {
                ForEach(model.tabStem == "bass" ? AppModel.bassTunings : AppModel.guitarTunings, id: \.self) { name in
                    Text(model.tabTuningName(name)).tag(name)
                }
            }
            .labelsHidden()
            .fixedSize()
            .help(model.t("Dengan tab yang sudah ada, nada yang sama diberi senar dan fret baru.",
                          "With a tab already there, the same notes get new strings and frets."))
            if let job = model.tabJob {
                ProgressView(value: job.progress).frame(width: 90)
                Text(job.stage == "fetching" ? model.t("Mengunduh model nada…", "Downloading the note model…")
                                             : model.t("Mendengarkan nada…", "Listening for notes…"))
                    .foregroundStyle(.secondary)
            } else {
                // Only where this Mac can run the note model; tabs found online work everywhere.
                if model.noteModel != nil {
                    Button(model.tabs[model.tabStem] == nil ? model.t("Tulis tab", "Transcribe") : model.t("Tulis ulang", "Transcribe again")) {
                        model.transcribe()
                    }
                    .disabled(model.splittingGuitar && model.tabStem != "bass")
                    .help(model.tabs[model.tabStem] == nil ? model.t("Membuat draf tab dari stem ini.", "Makes a draft tab from this stem.")
                          : model.t("Menggantikan tab ini, termasuk perbaikannya (⌘Z membatalkan).", "Replaces this tab, corrections and all (⌘Z undoes it)."))
                }
                if made {
                    Button { deleting = true } label: { Image(systemName: "trash") }
                        .help(model.t("Hapus tab ini", "Delete this tab"))
                        .confirmationDialog(model.t("Hapus tab \(stemName(model.tabStem))?", "Delete the \(stemName(model.tabStem)) tab?"),
                                            isPresented: $deleting) {
                            Button(model.t("Hapus", "Delete"), role: .destructive) { model.deleteTab() }
                        } message: {
                            Text(model.t("Termasuk perbaikannya. ⌘Z mengembalikannya.", "Corrections and all. ⌘Z brings it back."))
                        }
                }
            }
            Spacer()
            Menu {
                ForEach(TabSite.allCases) { site in
                    Button(site.name) { openWindow(id: "web", value: site.search(tabSearch(model.song?.song ?? ""))) }
                }
            } label: {
                Label(model.t("Cari tab online", "Find tab online"), systemImage: "globe")
            }
            .fixedSize()
            .help(model.t("Buka tab lagu ini di Songsterr atau Ultimate Guitar, di jendela tersendiri.",
                          "Look up this song's tab on Songsterr or Ultimate Guitar, in a window of its own."))
            if made {
                Button { turn(to: page - 1, perBar) } label: { Image(systemName: "chevron.left") }
                    .disabled(page == 0)
                    .help(model.t("8 birama sebelumnya", "Previous 8 bars"))
                Text(model.t("Birama \(page * 8 + 1)–\(page * 8 + 8)", "Bars \(page * 8 + 1)–\(page * 8 + 8)"))
                    .monospacedDigit().foregroundStyle(.secondary)
                Button { turn(to: page + 1, perBar) } label: { Image(systemName: "chevron.right") }
                    .disabled(model.line.beats.count <= model.line.downbeat + (page + 1) * 8 * perBar)
                    .help(model.t("8 birama berikutnya", "Next 8 bars"))
            }
        }
    }

    private func turn(to page: Int, _ perBar: Int) {
        model.pickTab(nil)
        model.seek(beat: model.line.downbeat + page * 8 * perBar)
    }

    private func stemName(_ stem: String) -> String {
        switch stem {
        case "lead": return model.name(.lead)
        case "bass": return model.name(.bass)
        default: return model.name(.guitar)
        }
    }

    private var hint: String {
        if model.tabs[model.tabStem] == nil && model.tabJob == nil {
            return model.t("Belum ada tab untuk bagian ini. Tulis tab membuat draf dari stem-nya, atau cari tab online.",
                           "No tab for this part yet. Transcribe makes a draft from its stem, or find a tab online.")
        }
        return model.t("Draf otomatis, jadi periksa dengan telinga. Klik senar pada satu ketukan 1/16, ketik fret (dua angka untuk 10–24), Delete menghapus, panah berpindah (Shift: satu ketukan), Esc selesai, ⌘Z batal.",
                       "An automatic draft: check it by ear. Click a string at a 16th, type the fret (two digits for 10–24), Delete removes, arrows move (Shift: a beat), Esc lets go, ⌘Z undoes.")
    }
}

/// Four bars of tab: the strings, the bar lines, the frets, the selection and the playhead.
struct TabRow: View {
    @EnvironmentObject private var model: AppModel
    let firstBar: Int
    @ObservedObject var pulse: Pulse

    static let margin: CGFloat = 30
    static let top: CGFloat = 18
    static let gap: CGFloat = 15
    static let rhythmRoom: CGFloat = 38 // room below the strings for stems, beams and rests

    var body: some View {
        let tab = model.shownTab
        let strings = max(1, tab.tuning.count)
        let perBar = max(1, model.line.perBar)
        let first = (model.line.downbeat + firstBar * perBar) * 4
        let count = 4 * perBar * 4
        let notes = tab.notes.compactMap { note -> (Int, TabNote)? in
            let slot = model.slot(of: note)
            return (first..<(first + count)).contains(slot) ? (slot - first, note) : nil
        }
        let pick = model.tabPick.flatMap { (first..<(first + count)).contains($0.slot) ? TabPlace(slot: $0.slot - first, string: $0.string) : nil }
        GeometryReader { geometry in
            let width = geometry.size.width
            let step = (width - TabRow.margin - 8) / CGFloat(count)
            ZStack(alignment: .topLeading) {
                Canvas { context, _ in
                    draw(&context, tab: tab, strings: strings, perBar: perBar, count: count, step: step, notes: notes, pick: pick)
                }
                TabPlayhead(playhead: model.playhead, first: first, count: count, step: step,
                            height: TabRow.gap * CGFloat(strings - 1) + 12)
            }
            .contentShape(Rectangle())
            .onTapGesture { location in
                let x = (location.x - TabRow.margin) / step
                guard x >= 0, x < CGFloat(count) else { return model.pickTab(nil) }
                let row = Int(((location.y - TabRow.top) / TabRow.gap).rounded())
                let string = min(max(0, strings - 1 - row), strings - 1)
                NSApp.keyWindow?.makeFirstResponder(nil) // typed digits go to the tab, not a cue name
                model.pickTab(TabPlace(slot: first + Int(x), string: string))
            }
        }
        .frame(height: TabRow.top + TabRow.gap * CGFloat(strings - 1) + TabRow.rhythmRoom)
        .accessibilityElement()
        .accessibilityLabel(model.t("Tab, birama \(firstBar + 1) sampai \(firstBar + 4)", "Tab, bars \(firstBar + 1) to \(firstBar + 4)"))
    }

    private func draw(_ context: inout GraphicsContext, tab: Tab, strings: Int, perBar: Int, count: Int, step: CGFloat,
                      notes: [(Int, TabNote)], pick: TabPlace?) {
        func x(_ slot: Int) -> CGFloat { TabRow.margin + CGFloat(slot) * step }
        func y(_ string: Int) -> CGFloat { TabRow.top + CGFloat(strings - 1 - string) * TabRow.gap }
        let right = x(count)
        var lines = Path()
        for string in 0..<strings {
            lines.move(to: CGPoint(x: TabRow.margin, y: y(string)))
            lines.addLine(to: CGPoint(x: right, y: y(string)))
            context.draw(Text(tab.tuning.indices.contains(string) ? noteLetter(tab.tuning[string]) : "")
                            .font(.caption).foregroundColor(.secondary),
                         at: CGPoint(x: TabRow.margin / 2, y: y(string)))
        }
        context.stroke(lines, with: .color(.secondary.opacity(0.55)), lineWidth: 1)
        var bars = Path()
        for bar in 0...4 {
            let at = x(bar * perBar * 4)
            bars.move(to: CGPoint(x: at, y: y(strings - 1)))
            bars.addLine(to: CGPoint(x: at, y: y(0)))
            if bar < 4 {
                context.draw(Text("\(firstBar + bar + 1)").font(.caption2).foregroundColor(.secondary),
                             at: CGPoint(x: at + 3, y: TabRow.top - 11), anchor: .leading)
            }
        }
        context.stroke(bars, with: .color(.primary), lineWidth: 1.2)
        let width = max(step, 14)
        for bar in 0..<4 {
            let start = bar * perBar * 4
            let onsets = Set(notes.map(\.0).filter { (start..<(start + perBar * 4)).contains($0) }.map { $0 - start })
            drawRhythm(&context, rhythm(onsets: onsets, perBar: perBar),
                       x: { x(start + $0) + width / 2 }, top: y(0) + 9, bottom: y(0) + TabRow.rhythmRoom - 6)
        }
        if let pick {
            let box = CGRect(x: x(pick.slot), y: y(pick.string) - TabRow.gap / 2, width: max(step, 14), height: TabRow.gap)
            context.fill(Path(roundedRect: box, cornerRadius: 3), with: .color(.accentColor.opacity(0.3)))
            context.stroke(Path(roundedRect: box, cornerRadius: 3), with: .color(.accentColor), lineWidth: 1)
        }
        let background = Color(nsColor: .controlBackgroundColor)
        for (slot, note) in notes {
            let text = "\(note.fret)"
            let middle = CGPoint(x: x(slot) + max(step, 14) / 2, y: y(note.string))
            let wide: CGFloat = text.count > 1 ? 15 : 9
            if pick != TabPlace(slot: slot, string: note.string) {
                context.fill(Path(CGRect(x: middle.x - wide / 2, y: middle.y - 6, width: wide, height: 12)), with: .color(background))
            }
            context.draw(Text(text).font(.system(size: 12, weight: .semibold).monospacedDigit()), at: middle)
        }
    }
}

extension TabRow {
    /// Stems hang from `top`; beams sit at `bottom`. `x(slot)`: the middle of a 16th within the bar.
    fileprivate func drawRhythm(_ context: inout GraphicsContext, _ marks: [RhythmMark], x: (Int) -> CGFloat,
                                top: CGFloat, bottom: CGFloat) {
        var ink = Path()
        var thin = Path()
        func beam(_ from: CGFloat, _ to: CGFloat, level: Int) {
            ink.addRect(CGRect(x: min(from, to), y: bottom - 3 - CGFloat(level) * 5, width: abs(to - from) + 1.2, height: 3))
        }
        func dot(_ x: CGFloat, _ y: CGFloat) { ink.addEllipse(in: CGRect(x: x + 3, y: y - 1.6, width: 3.2, height: 3.2)) }
        for mark in marks {
            switch mark {
            case .rest(let slot, let length):
                restGlyph(&thin, &ink, length, at: CGPoint(x: x(slot), y: (top + bottom) / 2))
            case .long(let slot, let length): // a quarter, half or whole: a stem, shorter for a half; none for a whole
                let at = x(slot)
                if length < 16 {
                    thin.move(to: CGPoint(x: at, y: top))
                    thin.addLine(to: CGPoint(x: at, y: length >= 8 ? (top + bottom) / 2 : bottom))
                }
                if length == 12 || length == 6 { dot(at, length >= 8 ? (top + bottom) / 2 : bottom) }
            case .group(let notes): // the notes inside one beat, beamed together
                for note in notes {
                    thin.move(to: CGPoint(x: x(note.slot), y: top))
                    thin.addLine(to: CGPoint(x: x(note.slot), y: bottom))
                }
                if notes.count == 1, let slot = notes.first?.slot, let length = notes.first?.length { // alone: flags
                    for level in 0..<(length == 1 ? 2 : 1) {
                        let y = bottom - CGFloat(level) * 5
                        ink.move(to: CGPoint(x: x(slot), y: y))
                        ink.addQuadCurve(to: CGPoint(x: x(slot) + 7, y: y - 9), control: CGPoint(x: x(slot) + 6, y: y - 2))
                        ink.addLine(to: CGPoint(x: x(slot) + 6, y: y - 8))
                        ink.addQuadCurve(to: CGPoint(x: x(slot), y: y - 3), control: CGPoint(x: x(slot) + 4, y: y - 3))
                        ink.closeSubpath()
                    }
                    if length == 3 { dot(x(slot), bottom) }
                    continue
                }
                beam(x(notes[0].slot), x(notes[notes.count - 1].slot), level: 0)
                for (i, note) in notes.enumerated() {
                    let (slot, length) = (note.slot, note.length)
                    if length == 3 { dot(x(slot), bottom - 6) }
                    guard length == 1 else { continue }
                    if i + 1 < notes.count, notes[i + 1].length == 1 {
                        beam(x(slot), x(notes[i + 1].slot), level: 1)
                    } else if !(i > 0 && notes[i - 1].length == 1) { // a 16th between longer notes: a short beam
                        let toward: CGFloat = i == 0 ? 6 : -6
                        beam(x(slot), x(slot) + toward, level: 1)
                    }
                }
            }
        }
        context.stroke(thin, with: .color(.primary), lineWidth: 1.2)
        context.fill(ink, with: .color(.primary))
    }

    private func restGlyph(_ thin: inout Path, _ ink: inout Path, _ length: Int, at c: CGPoint) {
        switch length {
        case 1, 2: // an eighth rest; a sixteenth has two hooks
            thin.move(to: CGPoint(x: c.x + 3, y: c.y - 6))
            thin.addLine(to: CGPoint(x: c.x - 1, y: c.y + 7))
            for hook in 0..<(length == 1 ? 2 : 1) {
                let y = c.y - 5 + CGFloat(hook) * 5
                ink.addEllipse(in: CGRect(x: c.x - 4, y: y - 2, width: 3.6, height: 3.6))
                thin.move(to: CGPoint(x: c.x - 2, y: y + 1))
                thin.addQuadCurve(to: CGPoint(x: c.x + 3 - CGFloat(hook) * 1.5, y: y - 1), control: CGPoint(x: c.x, y: y + 2))
            }
        case 4: // a quarter rest
            thin.move(to: CGPoint(x: c.x - 2, y: c.y - 8))
            thin.addLine(to: CGPoint(x: c.x + 2, y: c.y - 3))
            thin.addLine(to: CGPoint(x: c.x - 2, y: c.y + 1))
            thin.addLine(to: CGPoint(x: c.x + 2, y: c.y + 5))
            thin.addQuadCurve(to: CGPoint(x: c.x, y: c.y + 9), control: CGPoint(x: c.x - 4, y: c.y + 4))
        default: // a half rest sits on a line, a whole rest hangs from one
            thin.move(to: CGPoint(x: c.x - 7, y: c.y))
            thin.addLine(to: CGPoint(x: c.x + 7, y: c.y))
            ink.addRect(CGRect(x: c.x - 4.5, y: length >= 16 ? c.y : c.y - 3.5, width: 9, height: 3.5))
        }
    }
}

/// How a bar's notes are written in time: what each mark is, with lengths in 16ths.
enum RhythmMark: Equatable {
    case rest(slot: Int, length: Int)
    /// A note on a beat that lasts one or more whole beats (4, 8, 12 or 16).
    case long(slot: Int, length: Int)
    /// The notes starting inside one beat, each lasting until the next (or the beat's end): beamed together.
    case group([GroupNote])

    struct GroupNote: Equatable {
        let slot: Int
        let length: Int
    }
}

/// A tab keeps only when notes start, so each lasts until the next one: within its beat, or for whole
/// beats when it starts on one and nothing follows. Empty beats are rests (two beats at once from
/// beat 1 or 3, a whole bar at once). `onsets`: 16ths within the bar.
func rhythm(onsets: Set<Int>, perBar: Int) -> [RhythmMark] {
    let size = perBar * 4
    let sorted = onsets.filter { (0..<size).contains($0) }.sorted()
    var marks: [RhythmMark] = []
    var beat = 0
    while beat < perBar {
        let start = beat * 4
        let inside = sorted.filter { (start..<(start + 4)).contains($0) }
        if inside.isEmpty {
            var empty = 1 // empty beats in a row
            while beat + empty < perBar, !sorted.contains(where: { ((beat + empty) * 4..<((beat + empty) * 4 + 4)).contains($0) }) {
                empty += 1
            }
            if beat == 0 && empty == perBar {
                marks.append(.rest(slot: size / 2 - 1, length: 16)) // a whole bar's rest, in the middle
                break
            }
            var left = empty
            while left > 0 {
                let two = left >= 2 && beat.isMultiple(of: 2) && perBar % 2 == 0
                marks.append(.rest(slot: beat * 4, length: two ? 8 : 4))
                beat += two ? 2 : 1
                left -= two ? 2 : 1
            }
            continue
        }
        if inside == [start] {
            let next = sorted.first { $0 > start } ?? size
            let gap = next - start
            if gap >= 4 {
                let length = [16, 12, 8, 4].first { length in
                    length <= gap && (length < 8 || beat.isMultiple(of: 2)) && (length < 12 || beat == 0)
                } ?? 4
                marks.append(.long(slot: start, length: length))
                beat += length / 4
                continue
            }
        }
        if inside[0] > start { // a rest before the first note in the beat: an eighth, a sixteenth, or both
            let gap = inside[0] - start
            if gap >= 2 { marks.append(.rest(slot: start, length: 2)) }
            if gap % 2 == 1 { marks.append(.rest(slot: start + gap - 1, length: 1)) }
        }
        var group: [RhythmMark.GroupNote] = []
        for (i, slot) in inside.enumerated() {
            group.append(.init(slot: slot, length: (i + 1 < inside.count ? inside[i + 1] : start + 4) - slot))
        }
        marks.append(.group(group))
        beat += 1
    }
    return marks
}

/// Where the song is, across the tab; redrawn many times a second, so on its own.
private struct TabPlayhead: View {
    @ObservedObject var playhead: Playhead
    @EnvironmentObject private var model: AppModel
    let first: Int
    let count: Int
    let step: CGFloat
    let height: CGFloat

    var body: some View {
        let place = beatPlace(playhead.time + AppModel.edge, model.line.beats) * 4 - Double(first)
        if place >= 0 && place < Double(count) {
            Rectangle().fill(Color.accentColor)
                .frame(width: 2, height: height)
                .offset(x: TabRow.margin + CGFloat(place) * step, y: TabRow.top - 6)
                .allowsHitTesting(false)
        }
    }
}
