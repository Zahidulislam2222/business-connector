/// Decides when to sync: at start, after each change, when the signal comes back, and while something is made.
final class Courier: Sendable {
    private static let firstPause = 5_000
    private static let longestPause = 60_000
    private static let growthPercent = 150
    private static let shortest = 1_000
    private static let idle = 5 * 60_000

    private let sync: Sync
    private let store: Store
    private let now: Clock
    private let bell = Bell()
    private let open = Locked(false)

    init(_ sync: Sync, _ store: Store, now: @escaping Clock = systemClock) {
        self.sync = sync
        self.store = store
        self.now = now
    }

    func ask() {
        if open.value { Task { await bell.ring() } } else { Task { await sync.run() } }
    }

    /// The owner pulled the list, or the signal is back: nothing waits for the end of a pause.
    func askNow() async {
        try? await sync.endPauses()  // on a full phone the pauses stay, and the work with them
        ask()
    }

    /// Runs while the app is on the screen. A sync that is under way when it leaves the screen is not cut off.
    func whileOpen() async {
        open.change { $0 = true }
        defer { open.change { $0 = false } }
        var pause = Self.firstPause
        await run(opened: true)
        // Nothing helps but an update, so the server is left alone until the app is opened again.
        while !Task.isCancelled, !sync.status.value.updateNeeded {
            let next = try? await Outbox.nextTime(store.waitingNow())
            let untilNext = next.map { min(max($0 - now(), Self.shortest), Self.idle) } ?? Self.idle
            let rest = (try? await sync.waitsForServer()) == true ? min(pause, untilNext) : untilNext
            let asked = await bell.sleep(milliseconds: rest)
            if Task.isCancelled { return }
            pause = asked ? Self.firstPause : min(pause * Self.growthPercent / 100, Self.longestPause)
            await run(quick: !asked && rest < Self.idle)
        }
    }

    private func run(quick: Bool = false, opened: Bool = false) async {
        _ = await Task { [sync] in await sync.run(quick: quick, opened: opened) }.value
    }
}
