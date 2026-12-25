import SwiftUI
import UIKit

// For a short time only: which way keeps the clock of a closed iPhone Duo light on a dark band?
let way = UserDefaults.standard.string(forKey: "way") ?? "none"
let green = Color(red: 12 / 255, green: 59 / 255, blue: 49 / 255)
let bench = Color(red: 230 / 255, green: 237 / 255, blue: 234 / 255)

@main
struct Clock: App {
    @State private var paths: [Int: [Int]] = [:]
    @State private var tab = 0

    var body: some Scene {
        WindowGroup {
            TabView(selection: $tab) {
                ForEach(0..<3, id: \.self) { at in
                    NavigationStack(path: Binding { paths[at] ?? [] } set: { paths[at] = $0 }) {
                        Page(title: "Tab \(at)", kind: at).navigationDestination(for: Int.self) { kind in
                            Page(title: "Page \(kind)", kind: kind).toolbar(.hidden, for: .tabBar)
                        }
                    }
                    .modifier(Light(on: way == "stack"))
                    .tabItem { Label("Tab \(at)", systemImage: "house") }
                    .tag(at)
                }
            }
            .modifier(Light(on: way == "root" || way == "both"))
            .task {
                if way == "holder" { Holder.take() }
                try? await Task.sleep(for: .seconds(4))
                for step in 0..<12 {
                    tell("tab", step)
                    tab = step % 3
                    try? await Task.sleep(for: .seconds(2.5))
                    paths[tab] = [step % 4]
                    try? await Task.sleep(for: .seconds(2.5))
                    tell("page", step)
                    paths[tab] = [step % 4, (step + 1) % 4]
                    try? await Task.sleep(for: .seconds(2.5))
                    tell("second page", step)
                    paths[tab] = []
                    try? await Task.sleep(for: .seconds(2))
                }
                NSLog("CLOCK %@ done", way)
            }
        }
    }

    /// What iOS believes was asked for: 0 left to itself, 1 light, 3 dark.
    private func tell(_ what: String, _ step: Int) {
        guard let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene else { return }
        var (chain, next) = ([String](), scene.keyWindow?.rootViewController)
        while let one = next, chain.count < 8 {
            chain.append("\(String(describing: type(of: one)).prefix(28))=\(one.preferredStatusBarStyle.rawValue)")
            next = one.childForStatusBarStyle
        }
        let style = scene.statusBarManager?.statusBarStyle.rawValue ?? -1
        NSLog("CLOCK %@ %@ %d: style %d chain %@", way, what, step, style, chain.joined(separator: " > "))
    }
}

struct Page: View {
    let title: String
    let kind: Int
    @State private var here = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if kind % 2 == 1, !here { ProgressView() } else {
                    ForEach(0..<14, id: \.self) { Text("Row \($0) of \(title)").padding().background(.white) }
                }
            }.frame(maxWidth: .infinity, alignment: .leading).padding(16)
        }
        .task {
            try? await Task.sleep(for: .milliseconds(300))
            here = true
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if kind != 2 { Text("Main action").frame(maxWidth: .infinity).padding().background { Color.white.ignoresSafeArea() } }
        }
        .background(bench)
        .modifier(Band(title: "\(title) \(way)"))
    }
}

struct Band: ViewModifier {
    let title: String
    @State private var side = Band.last
    private static var last = false

    func body(content: Content) -> some View {
        content
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .principal) { Text(title).foregroundStyle(.white) } }
            .toolbarBackground(green, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbarColorScheme(.dark, for: .navigationBar)
            .toolbarColorScheme(side ? .dark : .light, for: .tabBar)
            .modifier(Light(on: way == "page" || way == "both"))
            .background { if way == "bar" { DarkBar() } }
            .onGeometryChange(for: Bool.self) { $0.safeAreaInsets.trailing > 40 && $0.safeAreaInsets.leading < 20 } action: {
                side = $0
                Band.last = $0
            }
            .overlay(alignment: .trailing) {
                if side { green.ignoresSafeArea(edges: [.trailing, .vertical]).frame(width: 0).allowsHitTesting(false) }
            }
            .overlay(alignment: .top) {
                green.ignoresSafeArea(edges: [.top, .horizontal]).frame(height: 0).allowsHitTesting(false)
            }
    }
}

struct Light: ViewModifier {
    let on: Bool

    func body(content: Content) -> some View {
        if on, #available(iOS 27, *) { content.toolbarColorScheme(.dark, for: .statusBar) } else { content }
    }
}

/// Around everything of SwiftUI: a page of UIKit that says light and asks nobody.
final class Holder: UIViewController {
    override var preferredStatusBarStyle: UIStatusBarStyle { .lightContent }
    override var childForStatusBarStyle: UIViewController? { nil }

    static func take() {
        guard let window = (UIApplication.shared.connectedScenes.first as? UIWindowScene)?.keyWindow,
              let inner = window.rootViewController else { return }
        let holder = Holder()
        window.rootViewController = holder
        holder.addChild(inner)
        inner.view.frame = holder.view.bounds
        inner.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        holder.view.addSubview(inner.view)
        inner.didMove(toParent: holder)
    }
}

/// Tells the bar of UIKit that it is dark. iOS asks the innermost stack of pages for the color of the clock.
struct DarkBar: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> Finder { Finder() }
    func updateUIViewController(_ finder: Finder, context: Context) {}

    final class Finder: UIViewController {
        override func viewWillAppear(_ animated: Bool) {
            super.viewWillAppear(animated)
            navigationController?.navigationBar.barStyle = .black
            navigationController?.setNeedsStatusBarAppearanceUpdate()
        }
    }
}
