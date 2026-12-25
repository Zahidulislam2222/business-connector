import SwiftUI
import UIKit

// The look: a job book with tear-off slips. See DESIGN.md.

extension Font {
    /// Bold and narrow, like the sign on a van, so that long amounts fit.
    private static func sign(_ style: TextStyle) -> Font { .system(style, weight: .bold).width(.condensed) }

    static let bigTitle = sign(.largeTitle)
    static let paperTitle = sign(.title)
    static let money = sign(.title2)
    static let bandTitle = sign(.title3)
}

extension DynamicTypeSize {
    /// At this size, things that stand side by side go below each other.
    var large: Bool { self >= .xxxLarge }
}

extension EnvironmentValues {
    /// True on the white of a card, a paper or the ground of the main action.
    @Entry var onCard = false
    /// Light or dark, as the phone is set. Read above the bars, because each bar has a look of its own, and a bar
    /// that takes its look from below itself would keep the first one forever.
    @Entry var look = ColorScheme.light
    /// The height between two parts of a list.
    @Entry var gap = Space.medium
    /// True on a page that lies on another one, so that there is a way back.
    @Entry var pushed = false
}

extension Tone {
    var color: Color {
        switch self {
        case .plain: Tint.softInk
        case .good: Tint.good
        case .wait: Tint.wait
        case .bad: Tint.bad
        }
    }

    var soft: Color {
        switch self {
        case .plain: Tint.plainSoft
        case .good: Tint.goodSoft
        case .wait: Tint.waitSoft
        case .bad: Tint.badSoft
        }
    }

    /// The same shape for the same kind of state everywhere, so that it is not told by color alone.
    var icon: String? {
        switch self {
        case .plain: nil  // nothing to do and nothing to celebrate
        case .good: "checkmark.circle.fill"
        case .wait: "info.circle.fill"
        case .bad: "exclamationmark.triangle.fill"
        }
    }
}

/// A list from top to bottom. Only one that can grow long makes its parts when they come near, because that way costs
/// something: one such list inside another froze a page on iOS 26, and the last button of a form had no place for
/// VoiceOver. So nothing inside a list may be a `LazyVStack` again.
private struct Column<Content: View>: View {
    let long: Bool
    let gap: CGFloat
    @ViewBuilder let content: Content

    var body: some View {
        Group {
            if long {
                LazyVStack(alignment: .leading, spacing: gap) { content }
            } else {
                VStack(alignment: .leading, spacing: gap) { content }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .environment(\.gap, gap)
    }
}

/// The height of a page. Not inside `Page`, because Swift 6.2 does not let a generic type into the closure that measures.
private struct Room: Equatable {
    /// Between the band and the tabs or the keyboard.
    var free = CGFloat.infinity
    /// With the edges, so that it stays the same while the keyboard is open.
    var whole = CGFloat.infinity
    var typing = false
}

/// One screen: title, the line that tells how things are, a list, and the main action where the thumb reaches.
struct Page<Content: View, Bottom: View>: View {
    @Environment(Services.self) private var services
    @Environment(\.verticalSizeClass) private var height
    @Environment(\.dynamicTypeSize) private var size
    @State private var room = Room()
    private let title: String
    private let below: String?
    private let gap: CGFloat
    private let pull: Bool
    private let long: Bool
    private let content: Content
    private let bottom: Bottom
    static var widest: CGFloat { 640 }

    /// `below`: a second line in the band. `pull`: pulling down asks the server; for screens that show what other
    /// devices may have changed. `long`: for lists without an end.
    init(
        _ title: String, below: String? = nil, gap: CGFloat = Space.medium, pull: Bool = false, long: Bool = false,
        @ViewBuilder content: () -> Content, @ViewBuilder bottom: () -> Bottom
    ) {
        (self.title, self.below, self.gap, self.pull, self.long) = (title, below, gap, pull, long)
        (self.content, self.bottom) = (content(), bottom())
    }

    var body: some View {
        let list = ScrollView {
            Column(long: long, gap: gap) {
                content
                if hasBottom, !docked { Block { bottom } }
            }
                .padding(Space.medium)
                .frame(maxWidth: Self.widest)
                .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
        Group {
            if pull { list.refreshable { await services.courier.askNow() } } else { list }
        }
        .safeAreaInset(edge: .top, spacing: 0) { StatusLine() }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if hasBottom, docked { Dock { bottom } }
        }
        .background(Tint.bench)
        .onGeometryChange(for: Room.self) {
            Room(
                free: $0.size.height, whole: $0.size.height + $0.safeAreaInsets.top + $0.safeAreaInsets.bottom,
                typing: $0.safeAreaInsets.bottom > 150)  // no bar is as high as a keyboard
        } action: { room = $0 }
        .band(title, below)
    }

    private var hasBottom: Bool { Bottom.self != EmptyView.self }

    /// On a phone on its side, with a short screen or with the keyboard open, large buttons would leave no height for
    /// the list, and on a low screen with the keyboard buttons of any size would. Then they come after the list.
    private var docked: Bool {
        if size.isAccessibilitySize, room.whole < 700 || room.free < 450 { return false }
        return !(height == .compact && size.large || room.free < (room.typing ? 320 : 200))
    }
}

extension Page where Bottom == EmptyView {
    init(
        _ title: String, below: String? = nil, gap: CGFloat = Space.medium, pull: Bool = false, long: Bool = false,
        @ViewBuilder content: () -> Content
    ) {
        self.init(title, below: below, gap: gap, pull: pull, long: long, content: content) { EmptyView() }
    }
}

private struct Band: ViewModifier {
    let title: String
    let below: String?
    @Environment(\.dynamicTypeSize) private var size
    @Environment(\.look) private var look
    @Environment(\.pushed) private var pushed
    @Environment(\.dismiss) private var dismiss
    @State private var side = Band.lastSide
    /// How the page before it was. A new page must be right from its first moment: iOS picks black or white for the
    /// clock then, and does not look again for a while.
    private static var lastSide = false

    func body(content: Content) -> some View {
        content
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .principal) {
                    VStack(spacing: 0) {
                        Text(title).font(.bandTitle).foregroundStyle(Tint.onMast)
                        // With large text the band has room for the title only.
                        if let below, !size.large {
                            Text(below).font(.caption).foregroundStyle(Tint.onMastSoft)
                        }
                    }
                    .lineLimit(1)
                    .accessibilityElement(children: .combine)
                    .accessibilityAddTraits(.isHeader)
                }
            }
            .toolbarBackground(ground, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbarColorScheme(.dark, for: .navigationBar)
            // The band is always dark, the tabs below are not.
            .toolbarColorScheme(side ? .dark : look, for: .tabBar)
            .navigationBarBackButtonHidden(ownGround && pushed)
            .toolbar { if ownGround, pushed { WayBack { dismiss() } } }
            .background { if ownGround { SwipeBack() } }
            .modifier(StaysThere())
            // The iPhone Duo puts the way back and the tabs at the side, on glass that is as dark as the band. There the
            // band goes on downwards, or they would be white on light gray.
            .onGeometryChange(for: Bool.self) { $0.safeAreaInsets.trailing > 40 && $0.safeAreaInsets.leading < 20 }
                action: {
                    side = $0
                    Band.lastSide = $0
                }
            .overlay(alignment: .trailing) {
                if side {
                    ground.ignoresSafeArea(edges: [.trailing, .vertical]).frame(width: 0)
                        .allowsHitTesting(false)
                        .accessibilityHidden(true)
                }
            }
            // On a phone with two screens the band starts below the edge, and the list would show above it.
            .overlay(alignment: .top) {
                ground.ignoresSafeArea(edges: [.top, .horizontal]).frame(height: 0)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
    }

    private var ground: Color { mast(look) }
}

/// The bar is dark in both looks. A color that follows the bar would always be the one for the dark look.
private func mast(_ look: ColorScheme) -> Color {
    var around = EnvironmentValues()
    around.colorScheme = look
    return Color(Tint.mast.resolve(in: around))
}

/// On the iPhone Duo the clock stands at the side. iOS makes it black or white for what lies below it at one moment, and
/// looks again only much later. A page that slides in moves its light list along below the clock, which then stayed
/// black on the dark band for some seconds. So there is dark ground below the clock that does not move with the pages.
struct ClockGround: ViewModifier {
    @Environment(\.look) private var look
    @State private var width: CGFloat = 0
    /// Below the clock and above the way back.
    private static let height: CGFloat = 160

    func body(content: Content) -> some View {
        content
            .onGeometryChange(for: CGFloat.self) {
                $0.safeAreaInsets.trailing > 40 && $0.safeAreaInsets.leading < 20 ? $0.safeAreaInsets.trailing : 0
            } action: { width = $0 }
            .overlay {
                if width > 0 {
                    mast(look).frame(width: width, height: Self.height)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topTrailing)
                        .ignoresSafeArea()
                        .allowsHitTesting(false)
                        .accessibilityHidden(true)
                }
            }
    }
}

/// On a low screen iOS 27 takes the band away while the list moves, and with it the way back and the title.
private struct StaysThere: ViewModifier {
    func body(content: Content) -> some View {
        #if compiler(>=6.4)
        if #available(iOS 27, *) { content.toolbarMinimizationBehavior(.never, for: .navigationBar) } else { content }
        #else
        content  // made with an Xcode that does not know iOS 27 yet
        #endif
    }
}

/// iOS 26 gives the glass under these buttons the look of the page, not of the band, and white words on light mint
/// cannot be read. No setting changes that, so there the buttons lie on a ground of their own. iOS 27 does it right,
/// and before iOS 26 there is no glass.
private let ownGround: Bool = {
    if #available(iOS 27, *) { return false }
    if #available(iOS 26, *) { return true }
    return false
}()

/// A word in the band. What it does is asked again before it happens.
struct BandItem: ToolbarContent {
    private let text: String
    private let place: ToolbarItemPlacement
    private let action: () -> Void

    init(_ text: String, at place: ToolbarItemPlacement = .topBarTrailing, action: @escaping () -> Void) {
        (self.text, self.place, self.action) = (text, place, action)
    }

    var body: some ToolbarContent {
        if #available(iOS 26, *), ownGround {
            ToolbarItem(placement: place) {
                Button(action: action) {
                    Text(text)
                        .fixedSize()  // the band would squeeze it to one letter
                        .padding(.horizontal, 14)
                        .frame(minHeight: Space.target)
                        .background(Tint.mastLight, in: Capsule())
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .foregroundStyle(Tint.onMast)
            }
            .sharedBackgroundVisibility(.hidden)
        } else {
            ToolbarItem(placement: place) { Button(text, action: action).foregroundStyle(Tint.onMast) }
        }
    }
}

/// The way back on iOS 26. Everywhere else it is the one of the system.
private struct WayBack: ToolbarContent {
    let action: () -> Void

    var body: some ToolbarContent {
        if #available(iOS 26, *) {
            ToolbarItem(placement: .topBarLeading) {
                Button(action: action) {
                    Image(systemName: "chevron.backward")
                        .fontWeight(.semibold)
                        .frame(width: Space.target, height: Space.target)
                        .background(Tint.mastLight, in: Circle())
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(Tint.onMast)
                .accessibilityLabel(Words.back)
                .accessibilityIdentifier("BackButton")
            }
            .sharedBackgroundVisibility(.hidden)
        }
    }
}

/// Without the system's button iOS also takes away the swipe from the edge. This gives it back, but never on the first
/// page, where there is nothing to go back to and the app would hang.
private struct SwipeBack: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> Finder { Finder() }

    func updateUIViewController(_ finder: Finder, context: Context) {}

    final class Finder: UIViewController, UIGestureRecognizerDelegate {
        override func viewWillAppear(_ animated: Bool) {
            super.viewWillAppear(animated)
            navigationController?.interactivePopGestureRecognizer?.delegate = self
        }

        func gestureRecognizerShouldBegin(_ swipe: UIGestureRecognizer) -> Bool {
            guard let pages = navigationController else { return false }
            return pages.viewControllers.count > 1 && pages.transitionCoordinator == nil
        }
    }
}

extension View {
    func band(_ title: String, _ below: String? = nil) -> some View { modifier(Band(title: title, below: below)) }
}

/// The main action lies on its own ground, right above the thumb.
private struct Dock<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        VStack(spacing: Space.small) { content }
            .environment(\.onCard, true)
            .padding(.horizontal, Space.medium)
            .padding(.vertical, 12)
            .frame(maxWidth: 640)
            .frame(maxWidth: .infinity)
            .background { Tint.card.ignoresSafeArea() }
            .overlay(alignment: .top) { Tint.hairline.ignoresSafeArea(edges: .horizontal).frame(height: 1) }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("dock")  // for the screen test: what lies below it is covered
    }
}

/// Words that belong together, on a white card. An edge is only for what is being approved or recorded.
struct Block<Content: View>: View {
    var edge: Color?
    var ground = Tint.card
    var radius = Space.cardRadius
    @ViewBuilder let content: Content

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: radius)
        VStack(alignment: .leading, spacing: Space.small) { content }
            .frame(maxWidth: .infinity, alignment: .leading)
            .environment(\.onCard, true)
            .padding(Space.medium)
            .background(ground, in: shape)
            .overlay { if let edge { shape.strokeBorder(edge, lineWidth: 2) } }
    }
}

/// A part of a paper that is longer than the screen. The parts follow each other without a gap and look like one
/// sheet; a fine line separates them.
struct PaperPart<Content: View>: View {
    var first = false
    var last = false
    @ViewBuilder let content: Content

    var body: some View {
        VStack(spacing: 0) {
            if !first { Tint.hairline.frame(height: 1).padding(.horizontal, Space.medium) }
            VStack(alignment: .leading, spacing: Space.small / 2) { content }
                .frame(maxWidth: .infinity, alignment: .leading)
                .environment(\.onCard, true)
                .padding(.horizontal, Space.medium)
                .padding(.vertical, 12)
        }
        .background(Tint.card, in: UnevenRoundedRectangle(
            topLeadingRadius: first ? Space.paperRadius : 0, bottomLeadingRadius: last ? Space.paperRadius : 0,
            bottomTrailingRadius: last ? Space.paperRadius : 0, topTrailingRadius: first ? Space.paperRadius : 0))
    }
}

/// One slip of the job book: the job above, and below the holes a stub that says how it stands. The stub has the color
/// of the state and always its words.
struct Docket: View {
    var title: String
    var about = ""
    var amount: String?
    var stub = ""
    var state: String
    var tone: Tone
    var more = ""
    var touch: (() -> Void)?
    @Environment(\.dynamicTypeSize) private var size

    var body: some View {
        if let touch {
            Button(action: touch) { slip }.buttonStyle(.plain)
        } else {
            slip.accessibilityElement(children: .combine)
        }
    }

    private var slip: some View {
        VStack(spacing: 0) {
            Group {
                if size.large {
                    VStack(alignment: .leading, spacing: 2) {
                        words
                        money
                    }.frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    HStack(alignment: .firstTextBaseline, spacing: Space.medium) {
                        words.frame(maxWidth: .infinity, alignment: .leading)
                        money.fixedSize()
                    }
                }
            }
            .padding(.horizontal, Space.medium)
            .padding(.vertical, 14)
            .background(Tint.card, in: Torn(above: true))
            VStack(alignment: .leading, spacing: 2) {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Space.medium) {
                        if !stub.isEmpty { Soft(stub) }
                        Spacer(minLength: 0)
                        StateMark(state, tone)
                    }
                    VStack(alignment: .leading, spacing: 2) {
                        if !stub.isEmpty { Soft(stub) }
                        StateMark(state, tone)
                    }
                }
                if !more.isEmpty { Soft(more) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, Space.medium)
            .padding(.vertical, 10)
            .background(tone.soft, in: Torn(above: false))
            .overlay(alignment: .top) { Holes() }
        }
        .multilineTextAlignment(.leading)
        .contentShape(Rectangle())
    }

    private var words: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.headline)
            if !about.isEmpty { Soft(about) }
        }
    }

    @ViewBuilder private var money: some View { if let amount { Text(amount).font(.money) } }
}

private let notch: CGFloat = 9
private let hole: CGFloat = 4

/// The row of holes along which a slip is torn.
private struct Holes: View {
    var body: some View {
        GeometryReader { place in
            let step = hole * 2.2
            Path { path in
                path.move(to: CGPoint(x: notch + step, y: 0))
                path.addLine(to: CGPoint(x: max(notch + step, place.size.width - notch - step / 2), y: 0))
            }
            .stroke(Tint.bench, style: StrokeStyle(lineWidth: hole, lineCap: .round, dash: [0.1, step]))
        }
        .frame(height: 0)
        .accessibilityHidden(true)
    }
}

/// One half of a slip: round corners outside, and half of a punched hole at each side of the tear.
private struct Torn: Shape {
    let above: Bool

    func path(in place: CGRect) -> Path {
        let (w, h, r) = (place.width, place.height, Space.docketRadius)
        var path = Path()
        path.move(to: CGPoint(x: r, y: 0))
        path.addLine(to: CGPoint(x: w - r, y: 0))
        path.addArc(center: CGPoint(x: w - r, y: r), radius: r, startAngle: .degrees(270), endAngle: .degrees(360), clockwise: false)
        path.addLine(to: CGPoint(x: w, y: h - notch))
        path.addArc(center: CGPoint(x: w, y: h), radius: notch, startAngle: .degrees(270), endAngle: .degrees(180), clockwise: true)
        path.addLine(to: CGPoint(x: notch, y: h))
        path.addArc(center: CGPoint(x: 0, y: h), radius: notch, startAngle: .degrees(0), endAngle: .degrees(-90), clockwise: true)
        path.addLine(to: CGPoint(x: 0, y: r))
        path.addArc(center: CGPoint(x: r, y: r), radius: r, startAngle: .degrees(180), endAngle: .degrees(270), clockwise: false)
        path.closeSubpath()
        return above ? path : path.applying(CGAffineTransform(a: 1, b: 0, c: 0, d: -1, tx: 0, ty: h))
    }
}

struct Heading: View {
    private let text: String

    init(_ text: String) { self.text = text }

    var body: some View { Text(text).font(.headline).accessibilityAddTraits(.isHeader) }
}

struct Soft: View {
    private let text: String

    init(_ text: String) { self.text = text }

    var body: some View { Text(text).font(.subheadline).foregroundStyle(Tint.softInk) }
}

/// A state in words. The color only repeats what the words say.
struct StateWords: View {
    private let text: String
    private let tone: Tone

    init(_ text: String, _ tone: Tone) { (self.text, self.tone) = (text, tone) }

    var body: some View { Text(text).font(.subheadline.weight(.semibold)).foregroundStyle(tone.color) }
}

struct StateMark: View {
    private let text: String
    private let tone: Tone

    init(_ text: String, _ tone: Tone) { (self.text, self.tone) = (text, tone) }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            if let icon = tone.icon { Image(systemName: icon).font(.subheadline).foregroundStyle(tone.color).accessibilityHidden(true) }
            StateWords(text, tone)
        }
    }
}

/// How things are, right under the band and as wide as it.
struct Strip<Content: View>: View {
    private let text: String
    private let tone: Tone
    private let content: Content

    init(_ text: String, _ tone: Tone, @ViewBuilder content: () -> Content = { EmptyView() }) {
        (self.text, self.tone, self.content) = (text, tone, content())
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.small) {
            StateMark(text, tone)
            content
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, Space.medium)
        .padding(.vertical, 10)
        .background(tone.soft)
    }
}

/// Something the owner should read before going on. A problem is read aloud when it appears.
struct Notice<Content: View>: View {
    private let text: String
    private let tone: Tone
    private let content: Content

    init(_ text: String, _ tone: Tone, @ViewBuilder content: () -> Content = { EmptyView() }) {
        (self.text, self.tone, self.content) = (text, tone, content())
    }

    var body: some View {
        Block(ground: tone.soft) {
            StateMark(text, tone)
            content.environment(\.onCard, false)
        }
        .onAppear { if tone == .bad { AccessibilityNotification.Announcement(text).post() } }
    }
}

struct MainButton: View {
    private let text: String
    private let icon: String?
    private let busy: Bool
    private let starts: Bool
    private let action: () -> Void
    @Environment(\.isEnabled) private var enabled

    /// `starts`: the yellow one. It starts a job, and there is only one in the app.
    init(_ text: String, icon: String? = nil, busy: Bool = false, starts: Bool = false, action: @escaping () -> Void) {
        (self.text, self.icon, self.busy, self.starts, self.action) = (text, icon, busy, starts, action)
    }

    var body: some View {
        Button(action: action) {
            HStack(spacing: Space.small) {
                if busy {
                    ProgressView().tint(starts ? Tint.onSignal : Tint.softInk).accessibilityLabel(Words.pleaseWait)
                } else if let icon {
                    Image(systemName: icon).accessibilityHidden(true)
                }
                Text(text).multilineTextAlignment(.center)
            }
            .font(.headline)
            .padding(.horizontal, Space.medium)
            .padding(.vertical, Space.small)
            .frame(maxWidth: .infinity, minHeight: starts ? 64 : 54)
        }
        .buttonStyle(Pressed(starts: starts, on: enabled && !busy))
        .disabled(busy)
    }

    private struct Pressed: ButtonStyle {
        let starts: Bool
        let on: Bool

        func makeBody(configuration: Configuration) -> some View {
            let down = configuration.isPressed
            let ground = starts ? (down ? Tint.signalDark : Tint.signal) : (down ? Tint.brandDark : Tint.brand)
            configuration.label
                .foregroundStyle(on ? (starts ? Tint.onSignal : Tint.onBrand) : Tint.softInk)
                .background(on ? ground : Tint.hairline, in: RoundedRectangle(cornerRadius: Space.controlRadius))
                .contentShape(Rectangle())
        }
    }
}

struct SideButton: View {
    private let text: String
    private let icon: String?
    private let wide: Bool
    private let tall: CGFloat
    private let action: () -> Void

    init(_ text: String, icon: String? = nil, wide: Bool = false, tall: CGFloat = Space.target, action: @escaping () -> Void) {
        (self.text, self.icon, self.wide, self.tall, self.action) = (text, icon, wide, tall, action)
    }

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if let icon { Image(systemName: icon).accessibilityHidden(true) }
                Text(text).multilineTextAlignment(.center)
            }
            .font(.body.weight(.medium))
            .padding(.horizontal, 14)
            .padding(.vertical, Space.small)
            .frame(maxWidth: wide ? .infinity : nil, minHeight: tall)
        }
        .buttonStyle(Quiet())
    }
}

/// Green on white, and white on every other ground, so that it does not sink in.
private struct Quiet: ButtonStyle {
    @Environment(\.onCard) private var onCard
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .foregroundStyle(enabled ? Tint.brand : Tint.softInk)
            .background(
                !enabled ? Tint.hairline : onCard ? Tint.brandSoft : Tint.card,
                in: RoundedRectangle(cornerRadius: Space.controlRadius))
            .opacity(configuration.isPressed ? 0.7 : 1)
            .contentShape(Rectangle())
    }
}

struct WordButton: View {
    private let text: String
    private let bad: Bool
    private let action: () -> Void

    init(_ text: String, bad: Bool = false, action: @escaping () -> Void) {
        (self.text, self.bad, self.action) = (text, bad, action)
    }

    var body: some View {
        Button(action: action) {
            Text(text).font(.body.weight(.medium)).foregroundStyle(bad ? Tint.bad : Tint.brand)
                .padding(.horizontal, Space.small).frame(minHeight: Space.target).contentShape(Rectangle())
        }.buttonStyle(.plain)
    }
}

struct Field: View {
    private let label: String
    @Binding private var value: String
    private let longest: Int
    private let lines: Int
    private let keyboard: UIKeyboardType
    private let hint: String?
    private let problem: String?
    @FocusState private var typing: Bool

    init(
        _ label: String, _ value: Binding<String>, longest: Int = 120, lines: Int = 1, keyboard: UIKeyboardType = .default,
        hint: String? = nil, problem: String? = nil
    ) {
        (self.label, _value, self.longest, self.lines) = (label, value, longest, lines)
        (self.keyboard, self.hint, self.problem) = (keyboard, hint, problem)
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Space.controlRadius)
        VStack(alignment: .leading, spacing: 4) {
            Soft(label).accessibilityHidden(true)
            Group {
                if lines > 1 {
                    TextField("", text: $value, axis: .vertical).lineLimit(lines...max(lines, 12))
                } else {
                    TextField("", text: $value)
                }
            }
            .focused($typing)
            .keyboardType(keyboard)
            .textInputAutocapitalization(keyboard == .default ? .sentences : .never)
            .autocorrectionDisabled(keyboard != .default)
            .submitLabel(.done)
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .frame(minHeight: 48)
            .background(Tint.card, in: shape)
            .overlay {
                shape.strokeBorder(problem != nil ? Tint.bad : typing ? Tint.brand : Tint.softInk, lineWidth: typing ? 2 : 1)
            }
            .contentShape(Rectangle())
            .onTapGesture { typing = true }
            .accessibilityLabel(label)
            .accessibilityHint(problem ?? hint ?? "")
            .onChange(of: value) {
                if value.unicodeScalars.count > longest {
                    value = String(String.UnicodeScalarView(value.unicodeScalars.prefix(longest)))
                }
            }
            if let below = problem ?? hint {
                Text(below).font(.footnote).foregroundStyle(problem == nil ? Tint.softInk : Tint.bad)
                    .accessibilityHidden(true)
            }
        }
    }
}

struct Tick: View {
    private let text: String
    @Binding private var on: Bool

    init(_ text: String, _ on: Binding<Bool>) { (self.text, _on) = (text, on) }

    var body: some View {
        Toggle(text, isOn: $on).toggleStyle(Box()).accessibilityAddTraits(on ? .isSelected : [])
    }

    private struct Box: ToggleStyle {
        func makeBody(configuration: Configuration) -> some View {
            Button { configuration.isOn.toggle() } label: {
                Mark(configuration.isOn ? "checkmark.square.fill" : "square", configuration.isOn) { configuration.label }
            }.buttonStyle(.plain)
        }
    }
}

/// One of several answers.
struct Choose: View {
    private let text: String
    private let chosen: Bool
    private let action: () -> Void

    init(_ text: String, _ chosen: Bool, action: @escaping () -> Void) {
        (self.text, self.chosen, self.action) = (text, chosen, action)
    }

    var body: some View {
        Button(action: action) {
            Mark(chosen ? "largecircle.fill.circle" : "circle", chosen) { Text(text) }
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(chosen ? .isSelected : [])
    }
}

private struct Mark<Words: View>: View {
    let icon: String
    let on: Bool
    let words: Words

    init(_ icon: String, _ on: Bool, @ViewBuilder words: () -> Words) {
        (self.icon, self.on, self.words) = (icon, on, words())
    }

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: icon).font(.title3).foregroundStyle(on ? Tint.brand : Tint.softInk).accessibilityHidden(true)
            words.multilineTextAlignment(.leading)
            Spacer(minLength: 0)
        }
        .frame(minHeight: Space.target)
        .contentShape(Rectangle())
    }
}

/// Words on the left and an amount on the right; when both do not fit, the amount goes below.
struct Pair: View {
    private let left: String
    private let right: String

    init(_ left: String, _ right: String) { (self.left, self.right) = (left, right) }

    var body: some View {
        SideBySide { Text(left) } right: { Text(right) }.accessibilityElement(children: .combine)
    }
}

struct SideBySide<Left: View, Right: View>: View {
    @ViewBuilder let left: Left
    @ViewBuilder let right: Right

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .firstTextBaseline, spacing: Space.medium) {
                left
                Spacer(minLength: 0)
                right
            }
            VStack(alignment: .leading, spacing: 2) {
                left
                right
            }.frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// The last line of a paper: what it comes to.
struct Total: View {
    let amount: String

    var body: some View {
        SideBySide { Text(Words.total).font(.headline) } right: { Text(amount).font(.paperTitle) }
            .accessibilityElement(children: .combine)
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .background(Tint.plainSoft, in: RoundedRectangle(cornerRadius: Space.controlRadius))
    }
}

/// Between two lines of a card.
private let seam: CGFloat = 1.5

/// Lines that follow each other are one card, and the ground shows between them.
struct Rows<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        VStack(spacing: seam) { content }.clipShape(RoundedRectangle(cornerRadius: Space.cardRadius))
    }
}

/// The same card for a list without an end, on a page or sheet that is `long`. It comes in pieces, so that a thousand
/// customers are not all made at once; the pieces touch and look like one card.
struct LongRows<Item: Identifiable, Row: View>: View {
    private let items: [Item]
    private let row: (Item) -> Row
    @Environment(\.gap) private var gap
    private static var most: Int { 20 }

    init(_ items: [Item], @ViewBuilder row: @escaping (Item) -> Row) { (self.items, self.row) = (items, row) }

    var body: some View {
        ForEach(Array(stride(from: 0, to: items.count, by: Self.most)), id: \.self) { start in
            let end = min(start + Self.most, items.count)
            let (top, bottom) = (start == 0 ? Space.cardRadius : 0, end == items.count ? Space.cardRadius : 0)
            VStack(spacing: seam) { ForEach(items[start..<end]) { row($0) } }
                .clipShape(UnevenRoundedRectangle(
                    topLeadingRadius: top, bottomLeadingRadius: bottom, bottomTrailingRadius: bottom, topTrailingRadius: top))
                .padding(.top, start == 0 ? 0 : seam - gap)
        }
    }
}

/// A line of a list that leads to another screen.
struct ListRow<End: View>: View {
    private let title: String
    private let below: String
    private let action: () -> Void
    private let end: End

    init(_ title: String, _ below: String = "", action: @escaping () -> Void, @ViewBuilder end: () -> End) {
        (self.title, self.below, self.action, self.end) = (title, below, action, end())
    }

    var body: some View {
        Button(action: action) {
            HStack(spacing: Space.medium) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.headline)
                    if !below.isEmpty { Soft(below) }
                }
                .multilineTextAlignment(.leading)
                Spacer(minLength: 0)
                end
            }
            .padding(.horizontal, Space.medium)
            .padding(.vertical, 10)
            .frame(minHeight: 60)
            .contentShape(Rectangle())
        }
        .buttonStyle(RowStyle())
    }

    private struct RowStyle: ButtonStyle {
        func makeBody(configuration: Configuration) -> some View {
            configuration.label.background(configuration.isPressed ? Tint.plainSoft : Tint.card)
        }
    }
}

extension ListRow where End == Further {
    init(_ title: String, _ below: String = "", action: @escaping () -> Void) {
        self.init(title, below, action: action) { Further() }
    }
}

struct Further: View {
    var body: some View {
        Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(Tint.softInk)
            .accessibilityHidden(true)
    }
}

/// How many things wait behind a line of a list.
struct Count: View {
    let number: Int

    var body: some View {
        if number == 0 { Further() } else {
            Text("\(number)").font(.footnote.bold()).foregroundStyle(Tint.onBrand)
                .padding(.horizontal, 9).padding(.vertical, 3).background(Tint.brand, in: Capsule())
                .accessibilityHidden(true)
        }
    }
}

/// What can be done with a file: a picture above one word, side by side.
struct Tile: View {
    private let text: String
    private let icon: String
    private let action: () -> Void

    init(_ text: String, icon: String, action: @escaping () -> Void) {
        (self.text, self.icon, self.action) = (text, icon, action)
    }

    var body: some View {
        Button(action: action) {
            VStack(spacing: 6) {
                Image(systemName: icon).font(.title3).accessibilityHidden(true)
                Text(text).font(.subheadline.weight(.medium)).multilineTextAlignment(.center)
            }
            .padding(Space.small)
            .frame(maxWidth: .infinity, minHeight: 72)
        }
        .buttonStyle(Quiet())
        .environment(\.onCard, true)
    }
}

/// A list without anything in it yet: an empty slip that says how the first one is made.
struct Empty: View {
    private let text: String

    init(_ text: String) { self.text = text }

    var body: some View {
        Text(text).foregroundStyle(Tint.softInk)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(Space.large)
            .overlay {
                RoundedRectangle(cornerRadius: Space.docketRadius)
                    .strokeBorder(Tint.line, style: StrokeStyle(lineWidth: 1.5, dash: [Space.small, Space.small]))
            }
    }
}

/// One of a few views of the same list.
struct Chip: View {
    private let text: String
    private let chosen: Bool
    private let action: () -> Void

    init(_ text: String, _ chosen: Bool, action: @escaping () -> Void) {
        (self.text, self.chosen, self.action) = (text, chosen, action)
    }

    var body: some View {
        Button(action: action) {
            Text(text).font(.subheadline.weight(.medium)).foregroundStyle(chosen ? Tint.onBrand : Tint.ink)
                .padding(.horizontal, 14).frame(minHeight: Space.target)
                .background(chosen ? Tint.brand : Tint.card, in: RoundedRectangle(cornerRadius: Space.controlRadius))
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(chosen ? .isSelected : [])
    }
}

struct Loading: View {
    var body: some View {
        ProgressView().frame(maxWidth: .infinity).padding(Space.large).accessibilityLabel(Words.loading)
    }
}

/// Buttons side by side, and in more rows when they do not fit.
struct Buttons<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View { Flow { content } }
}

private struct Flow: Layout {
    private let gap = Space.small

    private func rows(_ width: CGFloat, _ parts: Subviews) -> [(at: CGPoint, size: CGSize)] {
        var found: [(CGPoint, CGSize)] = []
        var (x, y, tall) = (CGFloat(0), CGFloat(0), CGFloat(0))
        for part in parts {
            var size = part.sizeThatFits(.unspecified)
            if size.width > width { size = part.sizeThatFits(ProposedViewSize(width: width, height: nil)) }
            if x > 0, x + size.width > width { (x, y, tall) = (0, y + tall + gap, 0) }
            found.append((CGPoint(x: x, y: y), size))
            x += size.width + gap
            tall = max(tall, size.height)
        }
        return found
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let found = rows(proposal.width ?? .infinity, subviews)
        let wide = found.map { $0.at.x + $0.size.width }.max() ?? 0
        return CGSize(width: wide, height: found.map { $0.at.y + $0.size.height }.max() ?? 0)
    }

    func placeSubviews(in place: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (part, spot) in zip(subviews, rows(place.width, subviews)) {
            part.place(
                at: CGPoint(x: place.minX + spot.at.x, y: place.minY + spot.at.y), proposal: ProposedViewSize(spot.size))
        }
    }
}

/// A form that comes up over the page. It closes by its button or when it is pulled down.
struct Sheet<Content: View>: View {
    private let title: String
    private let long: Bool
    private let content: Content
    @Environment(\.dismiss) private var dismiss

    init(_ title: String, long: Bool = false, @ViewBuilder content: () -> Content) {
        (self.title, self.long, self.content) = (title, long, content())
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                Column(long: long, gap: 12) { content }.padding(Space.medium)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(Tint.bench)
            .band(title)
            .toolbar {
                BandItem(Words.goBack, at: .topBarLeading) { dismiss() }
            }
        }
        .environment(\.pushed, false)
        .tint(Tint.brand)
        .foregroundStyle(Tint.ink)
        .presentationDragIndicator(.visible)
    }
}

extension View {
    /// A question before something that cannot be taken back.
    func question(
        _ title: String, _ text: String, yes: String, asked: Binding<Bool>, action: @escaping () -> Void
    ) -> some View {
        alert(title, isPresented: asked) {
            Button(yes, role: .destructive, action: action)
            Button(Words.goBack, role: .cancel) {}
        } message: { Text(text) }
    }
}
