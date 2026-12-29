import SwiftUI
import UniformTypeIdentifiers

struct ContentView: View {
    @EnvironmentObject private var model: AppModel
    @State private var dropping = false

    var body: some View {
        Group {
            switch model.screen {
            case .starting: ProgressView()
            case .setup: SetupView()
            case .start: StartView(dropping: dropping)
            case .splitting: SplittingView()
            case .mixer: MixerView()
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(nsColor: .windowBackgroundColor))
        .onDrop(of: [.fileURL], isTargeted: $dropping) { providers in
            guard let provider = providers.first else { return false }
            let model = self.model
            _ = provider.loadObject(ofClass: URL.self) { url, _ in
                guard let url else { return }
                Task { @MainActor in model.split(url) }
            }
            return true
        }
    }
}

struct SetupView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(model.t("Mesin pemisah belum siap", "The splitting engine isn't ready")).font(.largeTitle.weight(.semibold))
            if let problem = model.problem { Text(problem) }
            Text(model.t("Jalankan perintah ini di folder proyek StemSplitterZ, lalu buka lagi aplikasinya:",
                         "Run this in the StemSplitterZ project folder, then open the app again:"))
            Text("bash install.sh").font(.body.monospaced()).textSelection(.enabled)
        }
        .padding(40)
        .frame(maxWidth: 640, alignment: .leading)
    }
}

struct StartView: View {
    @EnvironmentObject private var model: AppModel
    @State private var urlText = ""
    let dropping: Bool

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                Text(model.t("Pisahkan lagu menjadi stem-stemnya", "Split a song into its stems"))
                    .font(.largeTitle.weight(.semibold))
                Button { chooseSong(model) } label: { target }
                    .buttonStyle(.plain)
                urlInput
                if let best = model.highQuality { modelPicker(best) }
                if let drumsep = model.kickModel { kickChoice(drumsep) }
                if let lead = model.leadModel { leadChoice(lead) }
                if let problem = model.problem { Warning(problem) }
                if !model.songs.isEmpty { library }
            }
            .padding(32)
            .frame(maxWidth: 1080)
            .frame(maxWidth: .infinity)
        }
    }

    private var urlInput: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(model.t("Atau tempel URL YouTube", "Or paste a YouTube URL"))
                .font(.headline)
            HStack(spacing: 10) {
                TextField(model.t("Tempel URL di sini…", "Paste URL here…"), text: $urlText)
                    .textFieldStyle(.roundedBorder)
                    .onSubmit { model.splitURL(urlText); urlText = "" }
                Button(model.t("Unduh & StemSplitterZ", "Download & Split")) {
                    model.splitURL(urlText)
                    urlText = ""
                }
                .disabled(urlText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
            Text(model.t("Mendukung YouTube dan situs lain yang didukung yt-dlp. Maksimal 10 menit.",
                         "Supports YouTube and other sites supported by yt-dlp. Up to 10 minutes."))
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private func modelPicker(_ best: ModelOption) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(model.t("Model pemisah", "Splitting model")).font(.headline)
            Picker(model.t("Model pemisah", "Splitting model"),
                   selection: Binding(get: { model.splitModel }, set: { model.choose(splitModel: $0) })) {
                Text(model.t("Standar (cepat)", "Standard (fast)")).tag("htdemucs_6s")
                Text(model.t("Kualitas tinggi (BS-RoFormer SW)", "High quality (BS-RoFormer SW)")).tag("bs-roformer-sw")
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .frame(maxWidth: 520)
            Text(model.splitModel == "bs-roformer-sw" ? highQualityNote(best) : model.t(
                "htdemucs_6s: cepat, dan bagian pertama sudah bisa didengar dalam beberapa detik.",
                "htdemucs_6s: quick, and the first part can be heard within seconds."))
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func kickChoice(_ drumsep: ModelOption) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Toggle(model.t("Pisahkan kick dari drum", "Separate the kick from the drums"),
                   isOn: Binding(get: { model.kickOn }, set: { model.choose(kick: $0) }))
            Text((drumsep.slow == true
                  ? model.t("Setelah lagu selesai dipisahkan, kick dipisahkan dari drum dalam beberapa menit di Mac ini, tanpa menghentikan lagu.",
                            "After a song is split, the kick is split off the drums in a few minutes on this Mac, without stopping the song.")
                  : model.t("Setelah lagu selesai dipisahkan, kick dipisahkan dari drum dalam sekitar satu menit, tanpa menghentikan lagu.",
                            "After a song is split, the kick is split off the drums in about a minute, without stopping the song."))
                 + (drumsep.ready ? "" : model.t(" Unduhan 437 MB saat pertama kali.", " Downloads 437 MB the first time."))
                 + model.t(" Lisensi DrumSep tidak diketahui, jadi pakai untuk keperluan pribadi saja.",
                           " DrumSep's licence is unknown, so keep it to personal use."))
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func leadChoice(_ lead: ModelOption) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Toggle(model.t("Pisahkan gitar melodi dan ritem", "Separate lead and rhythm guitar"),
                   isOn: Binding(get: { model.leadOn }, set: { model.choose(lead: $0) }))
            Text((lead.slow == true
                  ? model.t("Setelah lagu selesai dipisahkan, model AI memisahkan gitar melodi dari gitar ritem dalam beberapa menit di Mac ini, tanpa menghentikan lagu.",
                            "After a song is split, the AI model splits the lead off the rhythm guitar in a few minutes on this Mac, without stopping the song.")
                  : model.t("Setelah lagu selesai dipisahkan, model AI memisahkan gitar melodi dari gitar ritem dalam sekitar satu menit, tanpa menghentikan lagu.",
                            "After a song is split, the AI model splits the lead off the rhythm guitar in about a minute, without stopping the song."))
                 + (lead.ready ? "" : model.t(" Unduhan 337 MB saat pertama kali.", " Downloads 337 MB the first time."))
                 + model.t(" Lisensinya belum pasti, jadi pakai untuk keperluan pribadi saja.",
                           " Its licence is unverified, so keep it to personal use."))
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func highQualityNote(_ best: ModelOption) -> String {
        let fetch = best.ready ? "" : model.t(" Unduhan 700 MB saat pertama kali dipakai.", " Downloads 700 MB the first time.")
        let speed = best.slow == true
            ? model.t("Gitar, piano, drum, dan vokal lebih bersih, tetapi di Mac ini jauh lebih lambat: sekitar satu setengah kali panjang lagunya.",
                      "Cleaner guitar, piano, drums and vocals, but much slower on this Mac: about one and a half times the song's length.")
            : model.t("Gitar, piano, drum, dan vokal lebih bersih, tetapi lebih lambat.", "Cleaner guitar, piano, drums and vocals, but slower.")
        return speed + fetch
            + model.t(" Lisensi bobot model ini tidak diketahui, jadi pakai untuk keperluan pribadi saja.",
                      " The licence of this model's weights is unknown, so keep it to personal use.")
    }

    private var target: some View {
        VStack(alignment: .leading, spacing: 0) {
            InkView().frame(height: 230)
            Divider()
            HStack(alignment: .firstTextBaseline, spacing: 16) {
                Text(model.t("Pilih lagu atau seret ke sini", "Choose a song or drop it here")).font(.title3.weight(.semibold))
                Text(limits).foregroundStyle(.secondary)
            }
            .padding(16)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color(nsColor: .controlBackgroundColor))
        .overlay(Rectangle().stroke(dropping ? Color.accentColor : Color(nsColor: .separatorColor), lineWidth: dropping ? 3 : 1))
        .contentShape(Rectangle())
    }

    private var limits: String {
        let minutes = model.hello?.maxMinutes ?? 10
        let size = model.hello?.maxMegabytes ?? 200
        return model.t("WAV, FLAC, MP3, M4A, OGG, atau AIFF. Maksimal \(minutes) menit dan \(size) MB.",
                       "WAV, FLAC, MP3, M4A, OGG or AIFF. Up to \(minutes) minutes and \(size) MB.")
    }

    private var library: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(model.t("Lagu yang sudah dipisahkan", "Songs you have split")).font(.headline).padding(.bottom, 6)
            ForEach(model.songs) { item in
                Divider()
                Button { model.open(item.song) } label: {
                    HStack {
                        Text(item.song)
                        Spacer()
                        Text(clockText(item.seconds)).foregroundStyle(.secondary).monospacedDigit()
                    }
                    .padding(.vertical, 9)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(model.busy)
            }
        }
    }
}

struct SplittingView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(model.jobName).font(.largeTitle.weight(.semibold)).lineLimit(2)
            Text(model.stageText).font(.title3).monospacedDigit()
            if ["separating", "downloading", "fetching", "ffmpeg"].contains(model.job?.stage ?? "") { // with a percentage
                ProgressView(value: model.job?.progress ?? 0)
            } else {
                ProgressView().progressViewStyle(.linear)
            }
            Button(model.t("Batalkan", "Cancel")) { model.cancelSplit() }.disabled(model.job == nil)
        }
        .padding(40)
        .frame(maxWidth: 720)
    }
}

struct Warning: View {
    let text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        Label(text, systemImage: "exclamationmark.triangle.fill")
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.red.opacity(0.14))
    }
}

/// Six inks printed over each other: the song before it is split.
struct InkView: View {
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        Canvas { context, size in
            context.blendMode = scheme == .dark ? .plusLighter : .multiply
            for (index, stem) in Source.stems.filter({ $0 != .kick && $0 != .lead }).enumerated() {
                var bars = Path()
                let k = Double(index)
                for x in stride(from: 0.0, to: Double(size.width), by: 5) {
                    let height = InkView.height(x / Double(size.width), k) * Double(size.height) * 0.46
                    let half = max(1, height)
                    bars.addRect(CGRect(x: x, y: Double(size.height) / 2 - half, width: 3.2, height: half * 2))
                }
                context.fill(bars, with: .color(stem.color.opacity(scheme == .dark ? 0.45 : 0.6)))
            }
        }
        .accessibilityHidden(true)
    }

    private static func height(_ place: Double, _ k: Double) -> Double {
        let p = place * 2 * Double.pi
        let slow = abs(sin(p * (1.3 + k * 0.7) + k * 2.1) * sin(p * (0.5 + k * 0.23) + k))
        let fast = 0.55 + 0.45 * sin(p * (17 + k * 9) + k)
        return slow * fast * sin(place * Double.pi).squareRoot()
    }
}
