import Foundation

// Minimal launcher used inside snd.app.
//
// Running the Python daemon from an application bundle gives macOS a stable
// identity for the Microphone (audio capture) permission prompt. A bare
// LaunchAgent executable often gets denied silently.

var childPID: pid_t = 0

func forwardSignal(_ signalNumber: Int32) {
    if childPID > 0 {
        kill(childPID, signalNumber)
    }
}

signal(SIGTERM, forwardSignal)
signal(SIGINT, forwardSignal)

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

childPID = task.processIdentifier
task.waitUntilExit()
exit(task.terminationStatus)
