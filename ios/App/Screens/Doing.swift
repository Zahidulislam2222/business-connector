import Foundation
import Observation

/// Why something did not work: a code that the app has words for, and the server's own words for the rest.
struct Trouble: Equatable {
    var code: String
    var words = ""

    init(_ code: String, _ words: String = "") { (self.code, self.words) = (code, words) }

    init(_ problem: Problem) { self.init(problem.error, problem.message) }
}

/// One question to the server at a time.
@MainActor @Observable
final class Doing {
    private(set) var busy = false
    var trouble: Trouble?

    func ask<T: Sendable>(_ question: @escaping @MainActor () async -> Answer<T>) { ask(question) { _ in } }

    func ask<T: Sendable>(
        _ question: @escaping @MainActor () async -> Answer<T>,
        refused: @escaping @MainActor (Problem) -> Bool = { _ in false },
        then: @escaping @MainActor (T) async -> Void
    ) {
        if busy { return }
        busy = true
        trouble = nil
        Task {
            defer { busy = false }
            switch await question() {
            case .done(let value): await then(value)
            case .no(let problem): if !refused(problem) { trouble = Trouble(problem) }
            case .noSignal: trouble = Trouble("no_signal")
            case .stopped: trouble = Trouble("stopped")
            }
        }
    }
}
