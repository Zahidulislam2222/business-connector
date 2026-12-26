import Foundation

/// Carries questions to the server. No cookies, no cache, no redirects.
final class Web: Carrier {
    private enum Longest {
        static let silence: TimeInterval = 30
        static let answer: TimeInterval = 60
        static let upload: TimeInterval = 120
        static let download: TimeInterval = 600
    }

    private let answers = Web.session(Longest.answer)
    private let uploads = Web.session(Longest.upload)
    private let downloads = Web.session(Longest.download)
    private let stay = Stay()

    private static func session(_ longest: TimeInterval) -> URLSession {
        let how = URLSessionConfiguration.ephemeral
        how.timeoutIntervalForRequest = Longest.silence
        how.timeoutIntervalForResource = longest
        how.httpShouldSetCookies = false
        how.httpCookieStorage = nil
        how.urlCache = nil
        how.urlCredentialStorage = nil
        how.requestCachePolicy = .reloadIgnoringLocalCacheData
        return URLSession(configuration: how)
    }

    func ask(_ question: Question) async throws -> Reply {
        let request = try request(question)
        let (content, answer): (Data, URLResponse)
        if case .file(let file, _) = question.content {
            (content, answer) = try await uploads.upload(for: request, fromFile: file, delegate: stay)
        } else {
            (content, answer) = try await answers.data(for: request, delegate: stay)
        }
        return Reply(status: try status(answer), text: String(decoding: content, as: UTF8.self))
    }

    func load(_ question: Question, to file: URL) async throws -> (reply: Reply, sha256: String?) {
        let (place, answer) = try await downloads.download(for: request(question), delegate: stay)
        defer { try? FileManager.default.removeItem(at: place) }
        var reply = Reply(status: try status(answer))
        guard reply.ok else {
            reply.text = (try? String(contentsOf: place, encoding: .utf8)) ?? ""
            return (reply, nil)
        }
        if FileManager.default.fileExists(atPath: file.path) { try FileManager.default.removeItem(at: file) }
        try FileManager.default.moveItem(at: place, to: file)
        return (reply, (answer as? HTTPURLResponse)?.value(forHTTPHeaderField: "X-Content-SHA256"))
    }

    func stop() {
        for session in [answers, uploads, downloads] {
            session.getAllTasks { tasks in tasks.forEach { $0.cancel() } }
        }
    }

    private func status(_ answer: URLResponse) throws -> Int {
        guard let answer = answer as? HTTPURLResponse else { throw NoAnswer(why: "not an answer of a web server") }
        return answer.statusCode
    }

    private func request(_ question: Question) throws -> URLRequest {
        let address = question.query.isEmpty ? question.address : "\(question.address)?\(question.query)"
        guard let url = URL(string: address) else { throw NoAnswer(why: "no address") }
        var request = URLRequest(url: url)
        request.httpMethod = question.method
        question.headers.forEach { request.setValue($1, forHTTPHeaderField: $0) }
        switch question.content {
        case .none: break
        case .json(let text):
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = Data(text.utf8)
        case .form(let text):
            request.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
            request.httpBody = Data(text.utf8)
        case .file(_, let media):
            request.setValue(media, forHTTPHeaderField: "Content-Type")
        }
        return request
    }
}

/// A redirect is an answer like any other and is never followed, so no token goes to another address.
private final class Stay: NSObject, URLSessionTaskDelegate {
    func urlSession(
        _ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void
    ) {
        completionHandler(nil)
    }
}
