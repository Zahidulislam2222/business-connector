import Observation

enum Tab: CaseIterable, Hashable { case jobs, documents, customers, prices, more }

/// The places behind the tabs.
enum Place: Hashable {
    case note(String, speak: Bool = false, photo: Bool = false)
    case capture(String)
    case draft(String)
    case issue(String)
    case paper(String)
    case message(String)
    case customer(String?)
    case price(String?)
    case taxRates, reminders, requests, activity, needsYou, settings, business, reminderDays, ai, devices, licences
}

/// Ways between the screens.
@MainActor @Observable
final class Go {
    var tab = Tab.jobs
    var paths: [Tab: [Place]] = [:]

    func to(_ place: Place) {
        // A second tap while the screen is coming does nothing.
        if paths[tab]?.last != place { paths[tab, default: []].append(place) }
    }

    func to(_ document: Document) {
        to(document.state == States.draft ? .draft(document.id) : .paper(document.id))
    }

    /// The old place is done and leaves no trace on the way back.
    func instead(of old: Place, _ new: Place) {
        for tab in Tab.allCases {
            guard let at = paths[tab]?.lastIndex(of: old) else { continue }
            paths[tab]?[at] = new
        }
    }

    /// The draft was issued, here or on another device.
    func isIssued(_ id: String) {
        for tab in Tab.allCases {
            guard let path = paths[tab], path.contains(.draft(id)) || path.contains(.issue(id)) else { continue }
            var new: [Place] = []
            for place in path {
                let next = place == .draft(id) || place == .issue(id) ? Place.paper(id) : place
                if next != new.last { new.append(next) }
            }
            paths[tab] = new
        }
    }

    func showReminders() {
        tab = .more
        paths[.more] = [.reminders]
    }
}
