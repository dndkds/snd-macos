import Foundation

// Minimal launcher used inside snd.app.
//
// Running the Python daemon from an application bundle gives macOS a stable
// identity for the Microphone (audio capture) permission prompt. A bare
// LaunchAgent executable often gets denied silently.

let home = FileManager.default.homeDirectoryForCurrentUser
let script = home.appendingPathComponent(".local/bin/sndd").path
let python = "/usr/bin/python3"

let task = Process()
task.executableURL = URL(fileURLWithPath: python)
task.arguments = [script]

do {
    try task.run()
} catch {
    FileHandle.standardError.write(("snd: cannot start daemon: \(error)\n").data(using: .utf8)!)
    exit(1)
}

task.waitUntilExit()
exit(task.terminationStatus)
