// Render isolated note probes with the installed macOS sound bank, entirely offline.
// Run with a temporary output directory and a JSON list of MIDI program, pitch and frame count.
import AVFoundation
import Foundation

let args = CommandLine.arguments
let tests = try JSONDecoder().decode([[Int]].self, from: FileHandle.standardInput.readDataToEndOfFile())
let bank = URL(fileURLWithPath: "/System/Library/Components/CoreAudio.component/Contents/Resources/gs_instruments.dls")
let format = AVAudioFormat(standardFormatWithSampleRate: 22050, channels: 2)!
for (i, test) in tests.enumerated() {
    let engine = AVAudioEngine()
    let sampler = AVAudioUnitSampler()
    engine.attach(sampler)
    engine.connect(sampler, to: engine.mainMixerNode, format: format)
    try sampler.loadSoundBankInstrument(at: bank, program: UInt8(test[0]), bankMSB: 121, bankLSB: 0)
    try engine.enableManualRenderingMode(.offline, format: format, maximumFrameCount: 1024)
    try engine.start()
    sampler.startNote(UInt8(test[1]), withVelocity: 90, onChannel: 0)
    let buf = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 1024)!
    var out = Data()
    while out.count < test[2] * 4 {
        let frames = AVAudioFrameCount(min(1024, test[2] - out.count / 4))
        let status = try engine.renderOffline(frames, to: buf)
        guard status == .success && buf.frameLength > 0 else { throw CocoaError(.fileReadUnknown) }
        out.append(Data(bytes: buf.floatChannelData![0], count: Int(buf.frameLength) * 4))
    }
    engine.stop()
    try out.write(to: URL(fileURLWithPath: args[1]).appendingPathComponent("\(i).f32"))
}
