import Foundation
import Observation
import UserNotifications

/// Once a day, in the morning. The next days are planned while the app is open, because an iPhone does not wake an app
/// for this. The list in the app works without any of it.
@MainActor @Observable
final class Reminding: NSObject, UNUserNotificationCenterDelegate {
    private(set) var allowed = false
    /// Set when the owner tapped a notification.
    var opened = false

    private static let morning = 9
    private static let daysAhead = 30
    private static let name = "reminder-"

    @ObservationIgnored private var planned: [String: String] = [:]

    private var center: UNUserNotificationCenter { .current() }

    func start() {
        center.delegate = self
        Task { await look() }
    }

    func look() async { allowed = await center.notificationSettings().authorizationStatus == .authorized }

    /// True when the iPhone will still show its question; after a refusal only the settings help.
    func canAsk() async -> Bool { await center.notificationSettings().authorizationStatus == .notDetermined }

    func ask() async {
        _ = try? await center.requestAuthorization(options: [.alert, .sound])
        await look()
        planned = [:]
    }

    /// What each of the next mornings will say. No names and no amounts: a notification can be read on a locked phone.
    static func plan(_ documents: [Document], _ profile: Profile, today: Day, hour: Int) -> [String: String] {
        var days: [String: String] = [:]
        for ahead in (hour < morning ? 0 : 1)...daysAhead {
            let day = today.plus(ahead)
            let found = Reminder.all(documents, profile, today: day)
            if found.isEmpty { continue }
            let late = found.count(where: \.late)
            let quiet = found.count - late
            days[day.text] = [
                late > 0 ? Words.lateInvoices(late) : nil, quiet > 0 ? Words.quietQuotes(quiet) : nil,
            ].compactMap(\.self).joined(separator: ". ")
        }
        return days
    }

    func plan(_ documents: [Document], _ profile: Profile?) async {
        guard allowed else { return }
        let now = Calendar(identifier: .gregorian).dateComponents([.year, .month, .day, .hour], from: .now)
        guard let year = now.year, let month = now.month, let day = now.day, let hour = now.hour,
              let today = Day(year: year, month: month, day: day) else { return }
        let days = profile.map { Self.plan(documents, $0, today: today, hour: hour) } ?? [:]
        if days == planned { return }
        planned = days
        let old = await center.pendingNotificationRequests().map(\.identifier).filter { $0.hasPrefix(Self.name) }
        center.removePendingNotificationRequests(withIdentifiers: old)
        for (day, words) in days {
            if days != planned { return }  // a newer plan has taken over
            guard let parts = Day(day)?.parts else { continue }
            let content = UNMutableNotificationContent()
            content.title = Words.reminders
            content.body = words
            let at = DateComponents(year: parts.year, month: parts.month, day: parts.day, hour: Self.morning)
            let request = UNNotificationRequest(
                identifier: Self.name + day, content: content,
                trigger: UNCalendarNotificationTrigger(dateMatching: at, repeats: false))
            try? await center.add(request)
        }
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse
    ) async {
        await MainActor.run { opened = true }
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions { [.banner] }
}
