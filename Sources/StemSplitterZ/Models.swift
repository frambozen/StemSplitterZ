import SwiftUI

/// What the helper sends. Its snake_case names are converted while decoding.
struct Hello: Decodable {
    let version: String
    let maxMinutes: Int
    let maxMegabytes: Int
    let extensions: [String]
    let settings: Settings
    let models: [ModelOption]
}

struct Settings: Decodable {
    let lang: String?
    let routes: [String: [Int]]
    let device: String
    let model: String?
    let kick: Bool?
    let lead: Bool?
}

/// A splitting model: whether this Mac can run it, and whether it is downloaded yet.
struct ModelOption: Decodable {
    let id: String
    let available: Bool
    let ready: Bool
    /// Much slower on this Mac than on Apple silicon (an Intel Mac's GPU).
    let slow: Bool?
}

struct SongItem: Decodable, Identifiable {
    let song: String
    let seconds: Double
    var id: String { song }
}

struct Job: Decodable {
    let id: String
    let name: String
    let state: String
    let stage: String
    let progress: Double
    let error: String?
    let song: String?
    let preview: Preview?

    var running: Bool { state == "waiting" || state == "working" }
}

/// Stems still being split: float WAVs of the full length, filled in cell by cell.
struct Preview: Decodable {
    let files: [String]
    let seconds: Double
    let cell: Double
    let ready: [Bool]
    let peaks: [[Double]]
}

struct Song: Decodable {
    var song: String
    let folder: String
    let seconds: Double
    var peaks: [[Double]]
    /// The kick has been split off the drums.
    var kick: Bool = false
    /// The lead has been split off the guitar, which is now the rhythm.
    var lead: Bool = false
    /// The page the song was downloaded from, when it came from a URL.
    var url: String? = nil
    /// "kick" and "lead": split off after this song, as chosen when it was split.
    var planned: [String] = []
    /// How the guitar stem split into lead and rhythm, once it has been.
    var guitarSplit: GuitarSplit? = nil
}

/// Whether the guitar's stereo picture suited a lead/rhythm split, and why not.
struct GuitarSplit: Decodable {
    let suitable: Bool
    let reason: String
    let wide: Double
    let middle: Double
    let side: Double
    /// "stereo" or "model".
    let method: String?
}

/// The kick being split off the drums: "none", "working" (stage "fetching" or "splitting"), "done" or "failed".
struct KickJob: Decodable {
    let state: String
    let stage: String
    let progress: Double
    let error: String?
}

/// Whether lead and rhythm were merged back into one guitar (false: it was one already).
struct Merged: Decodable {
    let merged: Bool
}

/// A guitar split being made: "working" (stage "fetching" or "splitting"), "done" or "failed".
struct GuitarJob: Decodable {
    let state: String
    let stage: String
    let progress: Double
    let error: String?
    let result: GuitarSplit?
}

/// Detailed waveform peaks, `rate` per second, for zooming in.
struct Wave: Decodable {
    let rate: Double
    let peaks: [[Double]]
}

/// The part of the song the tracks show.
struct TimeWindow: Equatable {
    var start: Double
    var span: Double
    var end: Double { start + span }

    func x(_ time: Double, _ width: Double) -> Double { (time - start) / span * width }
    func time(_ x: Double, _ width: Double) -> Double { start + x / max(width, 1) * span }
}

/// A grid line: where it falls on screen, and its bar number when it starts a bar.
struct GridMark {
    let x: Double
    let bar: Int?
}

/// The beats inside `window`, thinned out so lines stay at least `spacing` points apart.
/// The tempo in force at `time`: the last tempo mark at or before it.
func tempo(at time: Double, _ line: Line) -> Double? {
    line.tempos.last { $0.t <= time + 0.05 }?.bpm ?? line.tempos.first?.bpm
}

/// The stretch of steady tempo around `time`, as the ruler marks it: its first and last bar, and its tempo.
func tempoStretch(at time: Double, _ line: Line) -> (from: Int, to: Int, bpm: Int)? {
    guard !line.beats.isEmpty, !line.tempos.isEmpty else { return nil }
    let index = line.tempos.lastIndex { $0.t <= time + 0.05 } ?? 0
    let lastBar = (line.beats.count - 1 - line.downbeat) / max(1, line.perBar) + 1
    let mark = line.tempos[index]
    let to = index + 1 < line.tempos.count ? line.tempos[index + 1].bar - 1 : lastBar
    return (mark.bar, max(mark.bar, to), Int(mark.bpm.rounded()))
}

func gridMarks(_ line: Line, _ window: TimeWindow, width: Double, spacing: Double) -> [GridMark] {
    let beats = line.beats
    guard beats.count > 1, width > 0 else { return [] }
    let beat = (beats[beats.count - 1] - beats[0]) / Double(beats.count - 1) / window.span * width
    var every = 1 // bars
    while beat * Double(line.perBar * every) < spacing && every < 1024 { every *= 2 }
    var marks: [GridMark] = []
    let first = max(0, lowerBound(beats, window.start) - 1)
    let last = min(beats.count, lowerBound(beats, window.end) + 1)
    for index in first..<max(first, last) {
        let step = index - line.downbeat
        let x = window.x(beats[index], width)
        if step.isMultiple(of: line.perBar) {
            let bar = step / line.perBar
            if bar.isMultiple(of: every) { marks.append(GridMark(x: x, bar: bar + 1)) }
        } else if beat >= spacing {
            marks.append(GridMark(x: x, bar: nil))
        }
    }
    return marks
}

struct Cue: Decodable {
    let t: Double
    let name: String
    /// A take recorded for this cue, in the song folder's .ssz-voices; the spoken name when nil.
    let voice: String?
}

struct Chord: Decodable {
    let t: Double
    let root: Int?
    let kind: String
    let name: String
    let frets: [Int]
}

struct Cell: Decodable {
    let name: String
    let fresh: Bool
}

/// Where the tempo changes, as a score marks it: from this bar (1 is the first), at time `t`.
struct TempoMark: Decodable {
    let bar: Int
    let t: Double
    let bpm: Double
}

/// Beats, chords and cues, as the helper prepared them for display.
struct Line: Decodable {
    var beats: [Double] = []
    var downbeat = 0
    var perBar = 4
    var sure = true
    var bpm = 0.0
    var tempos: [TempoMark] = []
    var cues: [Cue] = []
    var chords: [Chord] = []
    var cells: [Cell] = []
    var letters: [String] = []
    var keyLetter = ""
    var keyMode = ""
    var undo = 0 // changes to the beats that can be undone
    var scale: Scale?
}

/// The song's key, in the key being practised, and where its root is on the neck in standard tuning.
struct Scale: Decodable {
    let root: Int
    let mode: String
    let notes: [String]
    let pentatonic: [String]
    let relative: String
    let relativeMode: String
    let lowE: Int // fret of the root on the low E string
    let aString: Int // and on the A string
    let box: Int // fret where the first box of the minor pentatonic starts
}

/// One note of a tab: when it starts (the time of the 16th it sits on), and where on the neck.
/// Strings count from the lowest, 0.
struct TabNote: Decodable, Equatable {
    var t: Double
    var string: Int
    var fret: Int
}

/// A stem's tab, as transcribed and then corrected. `tuning`: each string's open note (MIDI), low to high.
struct Tab: Decodable, Equatable {
    var tuningName: String
    var tuning: [Int]
    var notes: [TabNote]
}

/// Every tab of a song, by stem ("lead", "guitar" or "bass").
struct Tabs: Decodable {
    let tabs: [String: Tab]
}

/// A tab being transcribed: "working" (stage "fetching" or "listening"), "done" or "failed".
struct TabJob: Decodable {
    let state: String
    let stage: String
    let progress: Double
    let error: String?
    let stem: String?
}

/// Where a tab is being edited: a 16th (counted from the song's first beat) on one string.
struct TabPlace: Equatable {
    var slot: Int
    var string: Int
}

/// A time in beats (fractional, beat 0 at `beats[0]`), straight on past the first and last beat.
func beatPlace(_ time: Double, _ beats: [Double]) -> Double {
    guard beats.count > 1 else { return time * 2 } // no beats: 120 BPM
    let n = beats.count
    if time <= beats[0] { return (time - beats[0]) / (beats[1] - beats[0]) }
    if time >= beats[n - 1] { return Double(n - 1) + (time - beats[n - 1]) / (beats[n - 1] - beats[n - 2]) }
    let i = lowerBound(beats, time) // beats[i - 1] < time <= beats[i]
    return Double(i - 1) + (time - beats[i - 1]) / (beats[i] - beats[i - 1])
}

/// The inverse of `beatPlace`.
func beatTime(_ place: Double, _ beats: [Double]) -> Double {
    guard beats.count > 1 else { return place / 2 }
    let n = beats.count
    if place <= 0 { return beats[0] + place * (beats[1] - beats[0]) }
    if place >= Double(n - 1) { return beats[n - 1] + (place - Double(n - 1)) * (beats[n - 1] - beats[n - 2]) }
    let i = Int(place)
    return beats[i] + (place - Double(i)) * (beats[i + 1] - beats[i])
}

/// "E", "A", "E♭"…: the letter of a MIDI note.
func noteLetter(_ midi: Int) -> String {
    ["C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"][((midi % 12) + 12) % 12]
}

struct PracticeReply: Decodable {
    let state: String
    let progress: Double
    let files: [String]
}

struct Practice: Equatable {
    var speed = 100
    var key = 0
}

struct Device: Identifiable, Equatable {
    let uid: String
    let name: String
    let outputs: Int
    let isDefault: Bool
    var id: String { uid }
}

/// The ten things that can be sent to an output. The order matches engine.c: the six stems the
/// splitting models make, then the kick and the lead guitar, split off the drums and the guitar.
enum Source: Int, CaseIterable, Identifiable {
    case drums, bass, vocals, guitar, piano, other, kick, lead, click, cue

    /// In the engine's (and the helper's) order.
    static let stems: [Source] = [.drums, .bass, .vocals, .guitar, .piano, .other, .kick, .lead]
    /// As the tracks are shown: the kick just above the drums, the lead just above the guitar.
    static let lanes: [Source] = [.kick, .drums, .bass, .vocals, .lead, .guitar, .piano, .other]
    var id: Int { rawValue }
    var code: String { String(describing: self) }
    var isStem: Bool { rawValue < 8 }

    var color: Color {
        switch self {
        case .drums: return Color(red: 0.86, green: 0.29, blue: 0.20)
        case .kick: return Color(red: 0.62, green: 0.16, blue: 0.13)
        case .lead: return Color(red: 0.93, green: 0.66, blue: 0.13)
        case .bass: return Color(red: 0.25, green: 0.45, blue: 0.85)
        case .vocals: return Color(red: 0.82, green: 0.25, blue: 0.54)
        case .guitar: return Color(red: 0.76, green: 0.51, blue: 0.06)
        case .piano: return Color(red: 0.12, green: 0.59, blue: 0.49)
        case .other: return Color(red: 0.51, green: 0.42, blue: 0.75)
        case .click, .cue: return Color.primary
        }
    }
}

func clockText(_ seconds: Double) -> String {
    let whole = Int(max(0, seconds))
    return String(format: "%d:%02d", whole / 60, whole % 60)
}

/// Minutes, seconds and milliseconds, as "1:05.250".
func preciseClockText(_ seconds: Double) -> String {
    let ms = Int((max(0, seconds) * 1000).rounded())
    return String(format: "%d:%02d.%03d", ms / 60000, ms / 1000 % 60, ms % 1000)
}

/// "1:05.25", "1:05" or "65.25" as seconds; nil when it is not a time.
func parseClock(_ text: String) -> Double? {
    let parts = text.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ",", with: ".")
        .split(separator: ":", omittingEmptySubsequences: false)
    guard (1...2).contains(parts.count), let seconds = Double(parts[parts.count - 1]), seconds >= 0 else { return nil }
    if parts.count == 1 { return seconds }
    guard let minutes = Int(parts[0]), minutes >= 0, seconds < 60 else { return nil }
    return Double(minutes) * 60 + seconds
}

/// The first index whose value is not below `x`.
func lowerBound(_ list: [Double], _ x: Double) -> Int {
    var low = 0
    var high = list.count
    while low < high {
        let middle = (low + high) / 2
        if list[middle] < x { low = middle + 1 } else { high = middle }
    }
    return low
}
