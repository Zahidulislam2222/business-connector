import Foundation

/// A value that several tasks share.
final class Locked<Value>: @unchecked Sendable {
    private let lock = NSLock()
    private var held: Value

    init(_ value: Value) {
        held = value
    }

    var value: Value { lock.withLock { held } }

    @discardableResult
    func change<T>(_ how: (inout Value) throws -> T) rethrows -> T { try lock.withLock { try how(&held) } }
}

/// A value that others can follow: they get it as it is now, and then each change.
final class Current<Value: Sendable & Equatable>: Sendable {
    private struct State {
        var now: Value
        var followers: [UUID: AsyncStream<Value>.Continuation] = [:]
    }

    private let state: Locked<State>

    init(_ value: Value) {
        state = Locked(State(now: value))
    }

    var value: Value { state.value.now }

    func change(_ how: (inout Value) -> Void) { change(first: { _ in }, how) }

    /// `first` runs before the new value is seen, and stops the change when it throws.
    func change(first: (Value) throws -> Void, _ how: (inout Value) -> Void) rethrows {
        try state.change { state in
            var next = state.now
            how(&next)
            guard next != state.now else { return }
            try first(next)
            state.now = next
            for follower in state.followers.values { follower.yield(next) }
        }
    }

    func set(_ value: Value) { change { $0 = value } }

    var values: AsyncStream<Value> {
        AsyncStream(bufferingPolicy: .bufferingNewest(1)) { follower in
            let id = UUID()
            state.change {
                $0.followers[id] = follower
                follower.yield($0.now)
            }
            follower.onTermination = { [state] _ in state.change { $0.followers[id] = nil } }
        }
    }
}

/// Lets one task in at a time, in the order in which they came.
actor Gate {
    private var busy = false
    private var waiting: [CheckedContinuation<Void, Never>] = []

    func pass<T: Sendable>(_ work: @Sendable () async throws -> T) async rethrows -> T {
        if busy { await withCheckedContinuation { waiting.append($0) } } else { busy = true }
        defer { if waiting.isEmpty { busy = false } else { waiting.removeFirst().resume() } }
        return try await work()
    }
}

/// Wakes sleepers early.
actor Bell {
    private var rung = false
    /// For a moment there can be two: one that is being stopped, and the one after it.
    private var sleepers: [Int: CheckedContinuation<Bool, Never>] = [:]
    private var night = 0

    func ring() {
        rung = sleepers.isEmpty
        for tonight in sleepers.keys { wake(tonight, true) }
    }

    /// True when it was rung, false when the time is over or the task was stopped.
    func sleep(milliseconds: Int) async -> Bool {
        if rung {
            rung = false
            return true
        }
        night += 1
        let tonight = night
        let clock = Task {
            try? await Task.sleep(for: .milliseconds(milliseconds))
            wake(tonight, false)
        }
        defer { clock.cancel() }
        return await withTaskCancellationHandler {
            await withCheckedContinuation { sleepers[tonight] = $0 }
        } onCancel: {
            Task { await wake(tonight, false) }
        }
    }

    private func wake(_ tonight: Int, _ rung: Bool) { sleepers.removeValue(forKey: tonight)?.resume(returning: rung) }
}

/// Milliseconds since 1970.
typealias Clock = @Sendable () -> Int

let systemClock: Clock = { Int(Date.now.timeIntervalSince1970 * 1000) }
