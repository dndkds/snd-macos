import Foundation
import CoreAudio

func addr(_ sel: AudioObjectPropertySelector,
          _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector: sel, mScope: scope, mElement: kAudioObjectPropertyElementMain)
}

let systemObject = AudioObjectID(kAudioObjectSystemObject)

func readUInt32(_ obj: AudioObjectID, _ a0: AudioObjectPropertyAddress) -> UInt32? {
    var a = a0
    var v: UInt32 = 0
    var size = UInt32(MemoryLayout<UInt32>.size)
    guard AudioObjectGetPropertyData(obj, &a, 0, nil, &size, &v) == noErr else { return nil }
    return v
}

func readString(_ obj: AudioObjectID, _ sel: AudioObjectPropertySelector) -> String? {
    var a = addr(sel)
    var cf: CFString? = nil
    var size = UInt32(MemoryLayout<CFString?>.size)
    guard AudioObjectGetPropertyData(obj, &a, 0, nil, &size, &cf) == noErr, let s = cf else { return nil }
    return s as String
}

func deviceIDs() -> [AudioDeviceID] {
    var a = addr(kAudioHardwarePropertyDevices)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(systemObject, &a, 0, nil, &size) == noErr else { return [] }
    let count = Int(size) / MemoryLayout<AudioDeviceID>.size
    var ids = [AudioDeviceID](repeating: 0, count: count)
    guard AudioObjectGetPropertyData(systemObject, &a, 0, nil, &size, &ids) == noErr else { return [] }
    return ids
}

func outputChannels(_ id: AudioDeviceID) -> Int {
    var a = addr(kAudioDevicePropertyStreamConfiguration, kAudioDevicePropertyScopeOutput)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(id, &a, 0, nil, &size) == noErr, size > 0 else { return 0 }
    let raw = UnsafeMutableRawPointer.allocate(byteCount: Int(size),
                                               alignment: MemoryLayout<AudioBufferList>.alignment)
    defer { raw.deallocate() }
    guard AudioObjectGetPropertyData(id, &a, 0, nil, &size, raw) == noErr else { return 0 }
    let abl = UnsafeMutableAudioBufferListPointer(raw.assumingMemoryBound(to: AudioBufferList.self))
    return abl.reduce(0) { $0 + Int($1.mNumberChannels) }
}

func transport(_ id: AudioDeviceID) -> String {
    guard let t = readUInt32(id, addr(kAudioDevicePropertyTransportType)) else { return "unknown" }
    switch t {
    case kAudioDeviceTransportTypeBuiltIn: return "builtin"
    case kAudioDeviceTransportTypeUSB: return "usb"
    case kAudioDeviceTransportTypeVirtual: return "virtual"
    case kAudioDeviceTransportTypeAggregate: return "aggregate"
    case kAudioDeviceTransportTypeHDMI: return "hdmi"
    case kAudioDeviceTransportTypeDisplayPort: return "displayport"
    case kAudioDeviceTransportTypeBluetooth: return "bluetooth"
    case kAudioDeviceTransportTypeAirPlay: return "airplay"
    case kAudioDeviceTransportTypePCI: return "pci"
    case kAudioDeviceTransportTypeFireWire: return "firewire"
    case kAudioDeviceTransportTypeThunderbolt: return "thunderbolt"
    default: return "other(\(t))"
    }
}

func defaultOutput() -> AudioDeviceID {
    readUInt32(systemObject, addr(kAudioHardwarePropertyDefaultOutputDevice)) ?? 0
}

@discardableResult
func setDefaultOutput(_ id: AudioDeviceID) -> Bool {
    var a = addr(kAudioHardwarePropertyDefaultOutputDevice)
    var v = id
    let st = AudioObjectSetPropertyData(systemObject, &a, 0, nil,
                                        UInt32(MemoryLayout<AudioDeviceID>.size), &v)
    guard st == noErr else { return false }
    var a2 = addr(kAudioHardwarePropertyDefaultSystemOutputDevice)
    AudioObjectSetPropertyData(systemObject, &a2, 0, nil,
                               UInt32(MemoryLayout<AudioDeviceID>.size), &v)
    return true
}

func name(_ id: AudioDeviceID) -> String {
    readString(id, kAudioObjectPropertyName) ?? "?"
}

func uid(_ id: AudioDeviceID) -> String {
    readString(id, kAudioDevicePropertyDeviceUID) ?? "?"
}

func findDevice(_ query: String) -> AudioDeviceID? {
    let ids = deviceIDs().filter { outputChannels($0) > 0 }
    if let id = ids.first(where: { uid($0) == query || name($0) == query }) { return id }
    let lower = query.lowercased()
    if let id = ids.first(where: { name($0).lowercased() == lower }) { return id }
    if let id = ids.first(where: { name($0).lowercased().contains(lower) }) { return id }
    return nil
}

func emit(_ prefix: String) {
    let id = defaultOutput()
    print("\(prefix)\tid=\(id)\tuid=\(uid(id))\tname=\(name(id))\ttransport=\(transport(id))")
    fflush(stdout)
}

func defaultChanged(_ objectID: AudioObjectID, _ numberAddresses: UInt32,
                    _ addresses: UnsafePointer<AudioObjectPropertyAddress>,
                    _ clientData: UnsafeMutableRawPointer?) -> OSStatus {
    emit("DEFAULT")
    return noErr
}

func devicesChanged(_ objectID: AudioObjectID, _ numberAddresses: UInt32,
                    _ addresses: UnsafePointer<AudioObjectPropertyAddress>,
                    _ clientData: UnsafeMutableRawPointer?) -> OSStatus {
    emit("DEVICES")
    return noErr
}

let args = CommandLine.arguments
let cmd = args.count > 1 ? args[1] : "list"

switch cmd {
case "list":
    let def = defaultOutput()
    for id in deviceIDs() {
        let ch = outputChannels(id)
        guard ch > 0 else { continue }
        print("\(id)\t\(ch)\t\(id == def ? 1 : 0)\t\(transport(id))\t\(uid(id))\t\(name(id))")
    }
case "current":
    let id = defaultOutput()
    print("\(id)\t\(uid(id))\t\(name(id))\t\(transport(id))")
case "set":
    guard args.count > 2 else {
        FileHandle.standardError.write("usage: sndwatch set <uid|name>\n".data(using: .utf8)!)
        exit(2)
    }
    guard let id = findDevice(args[2]) else {
        FileHandle.standardError.write("device not found: \(args[2])\n".data(using: .utf8)!)
        exit(3)
    }
    guard setDefaultOutput(id) else {
        FileHandle.standardError.write("failed to set default output\n".data(using: .utf8)!)
        exit(4)
    }
    print("\(id)\t\(uid(id))\t\(name(id))")
case "watch":
    var a1 = addr(kAudioHardwarePropertyDefaultOutputDevice)
    AudioObjectAddPropertyListener(systemObject, &a1, defaultChanged, nil)
    var a2 = addr(kAudioHardwarePropertyDevices)
    AudioObjectAddPropertyListener(systemObject, &a2, devicesChanged, nil)
    emit("START")
    RunLoop.main.run()
default:
    print("usage: sndwatch list|current|set <uid|name>|watch")
    exit(1)
}
