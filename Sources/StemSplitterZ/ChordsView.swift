import SwiftUI

struct ChordsView: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var pulse: Pulse

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            HStack(alignment: .top, spacing: 14) {
                hand(max(0, pulse.chord), model.t("Sekarang", "Now"))
                hand(max(0, pulse.chord) + 1, model.t("Berikutnya", "Next")).opacity(0.6)
            }
            .padding(14)
            .frame(width: 280, alignment: .leading)
            Divider()
            chart.frame(maxWidth: .infinity)
        }
        .frame(height: 190)
        .background(Color(nsColor: .controlBackgroundColor))
        .overlay(Rectangle().stroke(Color(nsColor: .separatorColor)))
    }

    private func hand(_ index: Int, _ title: String) -> some View {
        let chord = model.line.chords.indices.contains(index) ? model.line.chords[index] : nil
        return VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.callout).foregroundStyle(.secondary)
            Text(chord?.name ?? "").font(.title.weight(.semibold)).lineLimit(1).minimumScaleFactor(0.6)
            if let frets = chord?.frets, frets.count == 6 {
                GuitarShape(frets: frets).frame(width: 104, height: 98)
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    // Eight bars; the page turns as the song moves on.
    private var chart: some View {
        let perBar = max(1, model.line.perBar)
        let bar = pulse.beat < model.line.downbeat ? 0 : (pulse.beat - model.line.downbeat) / perBar
        let page = bar / 8
        return VStack(spacing: 0) {
            row(page * 8, perBar)
            Divider()
            row(page * 8 + 4, perBar)
        }
    }

    private func row(_ first: Int, _ perBar: Int) -> some View {
        HStack(spacing: 0) {
            ForEach(first..<(first + 4), id: \.self) { bar in
                if bar > first { Rectangle().fill(Color.primary).frame(width: 1.5) }
                measure(bar, perBar)
            }
        }
    }

    private func measure(_ bar: Int, _ perBar: Int) -> some View {
        HStack(spacing: 0) {
            ForEach(0..<perBar, id: \.self) { step in
                cell(bar * perBar + step, bar: bar, step: step)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func cell(_ index: Int, bar: Int, step: Int) -> some View {
        let cell = model.line.cells.indices.contains(index) ? model.line.cells[index] : nil
        let beat = index + model.line.downbeat
        return Button { model.seek(beat: beat) } label: {
            ZStack(alignment: .topLeading) {
                (pulse.beat == beat ? Color.accentColor.opacity(0.22) : Color.clear)
                Circle().fill(Color.secondary.opacity(cell == nil ? 0 : 0.5)).frame(width: 4, height: 4)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
                    .padding(.bottom, 12)
                if let cell, !cell.name.isEmpty {
                    Text(cell.name)
                        .font(.title3.weight(cell.fresh ? .semibold : .regular))
                        .foregroundStyle(cell.fresh ? Color.primary : Color.secondary)
                        .fixedSize()
                        .padding(.leading, 7)
                        .padding(.top, 10)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(cell == nil)
        .frame(minWidth: 0, maxWidth: .infinity)
        .zIndex(Double(16 - step)) // a long name may run over the next beat
        .accessibilityLabel("Bar \(bar + 1), \(step + 1) \(cell?.name ?? "")")
    }
}

struct GuitarShape: View {
    let frets: [Int]

    var body: some View {
        let used = frets.filter { $0 > 0 }
        let top = (used.max() ?? 0) <= 4 ? 1 : (used.min() ?? 1)
        Canvas { context, _ in
            func x(_ string: Int) -> CGFloat { 16 + CGFloat(string) * 14 }
            func y(_ fret: Double) -> CGFloat { 18 + CGFloat(fret) * 18 }
            var grid = Path()
            for string in 0..<6 {
                grid.move(to: CGPoint(x: x(string), y: y(0)))
                grid.addLine(to: CGPoint(x: x(string), y: y(4)))
            }
            for fret in 0..<5 {
                grid.move(to: CGPoint(x: x(0), y: y(Double(fret))))
                grid.addLine(to: CGPoint(x: x(5), y: y(Double(fret))))
            }
            context.stroke(grid, with: .color(.primary), lineWidth: 1)
            if top == 1 {
                context.fill(Path(CGRect(x: x(0) - 0.5, y: y(0) - 3, width: 71, height: 4)), with: .color(.primary))
            } else {
                context.draw(Text("\(top)").font(.caption), at: CGPoint(x: 96, y: y(0.5)))
            }
            for (string, fret) in frets.enumerated() {
                if fret > 0 {
                    let middle = CGPoint(x: x(string), y: y(Double(fret - top) + 0.5))
                    context.fill(Path(ellipseIn: CGRect(x: middle.x - 5.5, y: middle.y - 5.5, width: 11, height: 11)), with: .color(.primary))
                } else {
                    context.draw(Text(fret == 0 ? "○" : "×").font(.caption), at: CGPoint(x: x(string), y: 7))
                }
            }
        }
        .accessibilityLabel(frets.map { $0 < 0 ? "x" : String($0) }.joined(separator: " "))
    }
}

struct FixChordView: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var pulse: Pulse

    private var chord: Chord? {
        let index = max(0, pulse.chord)
        return model.line.chords.indices.contains(index) ? model.line.chords[index] : nil
    }

    var body: some View {
        SideSection(title: model.t("Perbaiki akor", "Fix the chords")) {
            Text(model.t("Akor di posisi ini", "Chord at this point")).font(.callout).foregroundStyle(.secondary)
            HStack(spacing: 8) {
                Picker("", selection: root) {
                    Text("–").tag(-1)
                    ForEach(Array(model.line.letters.enumerated()), id: \.offset) { index, letter in Text(letter).tag(index) }
                }
                .labelsHidden()
                .frame(width: 72)
                Picker("", selection: kind) {
                    ForEach(kinds, id: \.0) { code, title in Text(title).tag(code) }
                }
                .labelsHidden()
                .disabled(chord?.root == nil)
            }
            SideButton(model.t("Mulai akor baru di sini", "Start a new chord here")) { model.edit("new_chord") }
            SideButton(model.t("Hapus akor ini", "Remove this chord")) { model.edit("remove_chord") }.disabled(pulse.chord < 1)
            SideButton(model.t("Deteksi ulang", "Detect again")) { model.edit("detect_chords") }.disabled(model.busy)
        }
    }

    private var kinds: [(String, String)] {
        [("", model.t("mayor", "major")), ("m", "minor"), ("7", "7"), ("maj7", "maj7"), ("m7", "m7"),
         ("sus4", "sus4"), ("dim", "dim"), ("5", "5 (power)")]
    }

    private var root: Binding<Int> {
        Binding(get: { chord?.root ?? -1 }, set: { new in
            set(root: new < 0 ? nil : new, kind: chord?.kind ?? "")
        })
    }

    private var kind: Binding<String> {
        Binding(get: { chord?.kind ?? "" }, set: { new in set(root: chord?.root, kind: new) })
    }

    private func set(root: Int?, kind: String) {
        let value: Any = root.map { $0 as Any } ?? NSNull()
        model.edit("set_chord", ["root": value, "kind": kind])
    }
}
