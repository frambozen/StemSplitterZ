import CStemSplitterZAudio
import Foundation

/// A thin Swift face on the C engine. Use it from the main thread.
final class Player {
    private let engine: OpaquePointer

    init() {
        engine = ssz_create()
    }

    deinit {
        ssz_destroy(engine)
    }

    /// Hands the engine new files, beats, cues or a new loop. False if a file cannot be read.
    /// Songs of one non-zero `family` replace each other with no fade.
    func use(files: [String], speed: Int, line: Line, voices: [(Double, String)], loop: ClosedRange<Double>?,
             family: Int = 0) -> Bool {
        guard let song = ssz_song_new(Int32(speed)) else { return false }
        ssz_song_family(song, Int32(family))
        // "" leaves a stem's slot silent: a song whose kick is still in its drums.
        for (index, file) in files.enumerated() where !file.isEmpty && ssz_song_stem(song, Int32(index), file) != 0 {
            ssz_song_free(song)
            return false
        }
        ssz_song_beats(song, line.beats, Int32(line.beats.count), Int32(line.downbeat), Int32(line.perBar))
        for (time, file) in voices { _ = ssz_song_cue(song, time, file) }
        if let loop { ssz_song_loop(song, loop.lowerBound, loop.upperBound) }
        ssz_use_song(engine, song)
        return true
    }

    func play(countIn: Bool) { ssz_play(engine, countIn ? 1 : 0) }
    func pause() { ssz_pause(engine) }
    func seek(_ time: Double) { ssz_seek(engine, time) }
    var playing: Bool { ssz_is_playing(engine) != 0 }
    var position: Double { ssz_position(engine) }
    var count: Int { Int(ssz_count(engine)) }
    var waiting: Bool { ssz_is_waiting(engine) != 0 }

    /// For a song still being split. An empty list means all of it is ready.
    func ready(_ cells: [Bool], cell: Double) {
        let bytes = cells.map { UInt8($0 ? 1 : 0) }
        ssz_set_ready(engine, bytes, Int32(bytes.count), cell)
    }

    func set(_ source: Source, level: Double, on: Bool) {
        ssz_set_level(engine, Int32(source.rawValue), Float(level))
        ssz_set_on(engine, Int32(source.rawValue), on ? 1 : 0)
    }

    /// One output, or a left and right pair, counted from 1.
    func route(_ source: Source, to outputs: [Int]) {
        ssz_set_route(engine, Int32(source.rawValue), Int32(outputs[0]), Int32(outputs.count > 1 ? outputs[1] : 0))
    }

    func test(output: Int) { ssz_test_output(engine, Int32(output)) }

    // Devices

    static var deviceChanges: Int { Int(ssz_device_changes()) }

    static func devices() -> [Device] {
        let count = ssz_devices_refresh()
        return (0..<count).map { index in
            Device(uid: String(cString: ssz_device_uid(index)), name: String(cString: ssz_device_name(index)),
                   outputs: Int(ssz_device_outputs(index)), isDefault: ssz_device_is_default(index) != 0)
        }
    }

    func open(_ uid: String) -> Bool { ssz_open(engine, uid) == 0 }
    var outputs: Int { Int(ssz_open_outputs(engine)) }
}
