import Foundation

/// Where files live: private folders of the app, which no backup takes.
struct Files: Sendable {
    /// Voice and photos until the server has them.
    let notes: URL
    /// PDFs that were loaded once, so that they open without a signal.
    let papers: URL
    /// Copies for other apps, with a readable name. The system may empty this.
    let shared: URL
    /// Photos of old notes, loaded again to look at them.
    let seen: URL
    let root: URL

    private static let low = 200_000_000

    init(root: URL, caches: URL) throws {
        self.root = root
        notes = root.appending(path: "notes")
        papers = root.appending(path: "papers")
        shared = caches.appending(path: "shared")
        seen = caches.appending(path: "seen")
        for folder in [notes, papers] {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        }
        #if !os(Linux)
        var place = root
        var about = URLResourceValues()
        about.isExcludedFromBackup = true
        try place.setResourceValues(about)
        #endif
    }

    func note(_ name: String) -> URL { notes.appending(path: name) }

    func paper(_ id: String) -> URL { papers.appending(path: "\(id).pdf") }

    func isHere(_ file: URL) -> Bool { FileManager.default.fileExists(atPath: file.path) }

    /// A file that is not there is as good as removed.
    func remove(_ file: URL) { try? FileManager.default.removeItem(at: file) }

    /// Only what is really free counts: a recording cannot wait until the system has cleared the caches of others.
    var storageIsLow: Bool {
        let about = try? FileManager.default.attributesOfFileSystem(forPath: root.path)
        return ((about?[.systemFreeSize] as? NSNumber)?.intValue ?? .max) < Self.low
    }

    /// Nothing may be left of a business, so a file that cannot be removed is an error.
    func clear() throws {
        for folder in [notes, papers, shared, seen] where isHere(folder) {
            for file in try FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil) {
                try FileManager.default.removeItem(at: file)
            }
        }
    }

    /// Writes a file and waits until it is on the disk and not only in the memory of the phone.
    func write(_ content: Data, to file: URL) throws {
        try content.write(to: file)
        try Self.settle(file)
    }

    static func settle(_ file: URL) throws {
        let handle = try FileHandle(forUpdating: file)
        defer { try? handle.close() }
        #if os(Linux)
        try handle.synchronize()
        #else
        // Only this one also waits for the disk's own memory.
        if fcntl(handle.fileDescriptor, F_FULLFSYNC) == -1 { try handle.synchronize() }
        #endif
    }
}
