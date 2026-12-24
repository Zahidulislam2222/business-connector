import Foundation

/// A recording is written as ADTS, a plain row of AAC frames, because such a file stays readable when the app is
/// killed in the middle. This finds the whole frames in it; a broken end is left out.
struct Adts: Equatable {
    static let samples = 1024
    private static let rates = [
        96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350,
    ]

    let sampleRate: Int
    let channels: Int
    private let objectType: Int
    /// Where the sound of each frame is in the file.
    let frames: [Range<Int>]

    /// The two bytes that an M4A file needs to describe the sound (AudioSpecificConfig).
    var config: Data {
        let value = objectType << 11 | (Self.rates.firstIndex(of: sampleRate) ?? 0) << 7 | channels << 3
        return Data([UInt8(value >> 8 & 0xFF), UInt8(value & 0xFF)])
    }

    init?(_ data: Data) {
        let bytes = [UInt8](data)
        var sound: (rate: Int, channels: Int, type: Int)?
        var found: [Range<Int>] = []
        var place = 0
        while place + 7 <= bytes.count {
            guard bytes[place] == 0xFF, bytes[place + 1] & 0xF6 == 0xF0 else { break }
            let header = bytes[place + 1] & 1 == 1 ? 7 : 9
            let size = Int(bytes[place + 3] & 3) << 11 | Int(bytes[place + 4]) << 3 | Int(bytes[place + 5]) >> 5
            guard size > header, place + size <= bytes.count else { break }
            if sound == nil {
                let rate = Int(bytes[place + 2] >> 2 & 0xF)
                guard Self.rates.indices.contains(rate) else { return nil }
                sound = (
                    Self.rates[rate], Int(bytes[place + 2] & 1) << 2 | Int(bytes[place + 3] >> 6),
                    Int(bytes[place + 2] >> 6) + 1
                )
            }
            found.append(place + header..<place + size)
            place += size
        }
        guard let sound else { return nil }
        sampleRate = sound.rate
        channels = sound.channels
        objectType = sound.type
        frames = found
    }
}
