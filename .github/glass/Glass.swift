import SwiftUI
import UIKit

// For a short time only: which way makes the buttons in a dark band readable on iOS 26 in the light look?
let way = UserDefaults.standard.string(forKey: "way") ?? "a"
let green = Color(red: 12 / 255, green: 59 / 255, blue: 49 / 255)
let lighter = Color(red: 28 / 255, green: 84 / 255, blue: 71 / 255)

@main
struct Glass: App {
    @State private var path = [1]
    var body: some Scene {
        WindowGroup {
            TabView {
                NavigationStack(path: $path) {
                    Start().navigationDestination(for: Int.self) { _ in Inner().toolbar(.hidden, for: .tabBar) }
                }.tabItem { Label("One", systemImage: "house") }
            }
            .tint(Color(red: 11 / 255, green: 93 / 255, blue: 75 / 255))
        }
    }
}

struct Start: View { var body: some View { Text("Start").navigationTitle("Start") } }

struct Inner: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ScrollView { Text("Way \(way)").font(.largeTitle).foregroundStyle(.primary).padding(60) }
            .frame(maxWidth: .infinity)
            .background(Color(uiColor: UIColor { $0.userInterfaceStyle == .dark ? .black : .white }))
            .navigationTitle("Way \(way)")
            .navigationBarTitleDisplayMode(.inline)
            .modifier(Bar(dismiss: { dismiss() }))
            .toolbarBackground(green, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbarColorScheme(.dark, for: .navigationBar)
            .background { Hook() }
    }
}

struct Bar: ViewModifier {
    let dismiss: () -> Void

    func body(content: Content) -> some View {
        switch way {
        case "e":
            if #available(iOS 26, *) {
                content.toolbar {
                    ToolbarItem(placement: .topBarTrailing) { Button("Discard") {}.buttonStyle(.glassProminent).tint(lighter) }
                }
            } else { content }
        case "f", "g":
            if #available(iOS 26, *) {
                content.navigationBarBackButtonHidden(way == "g").toolbar {
                    if way == "g" {
                        ToolbarItem(placement: .topBarLeading) {
                            Button(action: dismiss) { Image(systemName: "chevron.backward") }
                                .foregroundStyle(.white).frame(width: 44, height: 44).background(lighter, in: Circle())
                        }.sharedBackgroundVisibility(.hidden)
                    }
                    ToolbarItem(placement: .topBarTrailing) {
                        Button("Discard") {}.foregroundStyle(.white).padding(.horizontal, 14).frame(minHeight: 44)
                            .background(lighter, in: Capsule())
                    }.sharedBackgroundVisibility(.hidden)
                }
            } else { content }
        default:
            content.toolbar { ToolbarItem(placement: .topBarTrailing) { Button("Discard") {}.foregroundStyle(.white) } }
        }
    }
}

struct Hook: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> Finder { Finder() }
    func updateUIViewController(_ finder: Finder, context: Context) {}

    final class Finder: UIViewController {
        override func didMove(toParent parent: UIViewController?) { super.didMove(toParent: parent); work() }
        override func viewWillAppear(_ animated: Bool) { super.viewWillAppear(animated); work() }
        override func viewDidAppear(_ animated: Bool) {
            super.viewDidAppear(animated)
            work()
            guard let stack = navigationController else { return NSLog("GLASS %@ no stack", way) }
            func tell(_ view: UIView, _ deep: Int) {
                let look = view.traitCollection.userInterfaceStyle == .dark ? "dark" : "light"
                NSLog("GLASS %@ %@%@ %@ %@", way, String(repeating: " ", count: deep), String(describing: type(of: view)), look,
                      NSCoder.string(for: view.frame))
                if deep < 9 { view.subviews.forEach { tell($0, deep + 1) } }
            }
            tell(stack.navigationBar, 0)
        }

        private func work() {
            guard let stack = navigationController else { return }
            let bar = stack.navigationBar
            switch way {
            case "b": bar.overrideUserInterfaceStyle = .dark
            case "c":
                stack.overrideUserInterfaceStyle = .dark
                stack.viewControllers.forEach { $0.overrideUserInterfaceStyle = .light }
            case "d":
                view.window?.overrideUserInterfaceStyle = .dark
                stack.viewControllers.forEach { $0.overrideUserInterfaceStyle = .light }
            case "f":
                if #available(iOS 26, *) {
                    for page in stack.viewControllers {
                        let back = UIBarButtonItem(title: "", style: .plain, target: nil, action: nil)
                        back.hidesSharedBackground = true
                        page.navigationItem.backBarButtonItem = back
                    }
                }
            case "g": stack.interactivePopGestureRecognizer?.delegate = nil
            case "h":
                let look = UINavigationBarAppearance()
                look.configureWithOpaqueBackground()
                look.backgroundColor = UIColor(green)
                look.titleTextAttributes = [.foregroundColor: UIColor.white]
                for item in stack.viewControllers.map(\.navigationItem) {
                    (item.standardAppearance, item.scrollEdgeAppearance, item.compactAppearance) = (look, look, look)
                }
                (bar.standardAppearance, bar.scrollEdgeAppearance, bar.compactAppearance) = (look, look, look)
                bar.overrideUserInterfaceStyle = .dark
            case "i": bar.tintColor = UIColor(green)
            default: break
            }
        }
    }
}
