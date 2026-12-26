import SwiftUI
import WebKit

/// Sites where players' tabs of a song can be looked up, in a window of their own.
enum TabSite: String, CaseIterable, Identifiable {
    case songsterr, ultimateGuitar
    var id: String { rawValue }

    var name: String { self == .songsterr ? "Songsterr" : "Ultimate Guitar" }

    func search(_ query: String) -> URL {
        var parts: URLComponents
        switch self {
        case .songsterr:
            parts = URLComponents(string: "https://www.songsterr.com/")!
            parts.queryItems = [URLQueryItem(name: "pattern", value: query)]
        case .ultimateGuitar:
            parts = URLComponents(string: "https://www.ultimate-guitar.com/search.php")!
            parts.queryItems = [URLQueryItem(name: "search_type", value: "title"), URLQueryItem(name: "value", value: query)]
        }
        return parts.url!
    }
}

/// A song's name as a search: "Guns N' Roses - Sweet Child O' Mine (Lyrics)" is "Guns N' Roses Sweet Child O' Mine".
func tabSearch(_ title: String) -> String {
    var text = title.replacingOccurrences(of: #"\([^)]*\)|\[[^\]]*\]|【[^】]*】"#, with: " ", options: .regularExpression)
    text = text.replacingOccurrences(of: #"(?i)\b(official\s+)?(lyrics?|lirik|lyric video|music video|audio|video)\s*$"#,
                                     with: " ", options: .regularExpression)
    text = text.replacingOccurrences(of: #"(?i)\s(feat|ft)\b.*$"#, with: " ", options: .regularExpression) // featured artists
    text = text.replacingOccurrences(of: #"\s+[-–—|]\s+"#, with: " ", options: .regularExpression)
    return text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
}

/// Whether a window shows a web page: the app's single-key shortcuts and sideways swipes leave it alone.
@MainActor
func showsWebPage(_ window: NSWindow?) -> Bool {
    func search(_ view: NSView) -> Bool { view is WKWebView || view.subviews.contains(where: search) }
    return window?.contentView.map(search) ?? false
}

/// The page, and where it can go.
@MainActor
final class WebPage: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    let view: WKWebView
    @Published var title = ""
    @Published var canGoBack = false
    @Published var canGoForward = false
    @Published var loading = false
    private var watching: [NSKeyValueObservation] = []

    init(_ start: URL) {
        let setup = WKWebViewConfiguration()
        setup.websiteDataStore = .default() // stays signed in, as in a browser
        view = WKWebView(frame: .zero, configuration: setup)
        // Some sites turn away an unknown browser; this is the Safari WebKit it is.
        view.customUserAgent = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
        view.allowsBackForwardNavigationGestures = true
        super.init()
        view.navigationDelegate = self
        view.uiDelegate = self
        watching = [
            view.observe(\.title) { [weak self] web, _ in Task { @MainActor in self?.title = web.title ?? "" } },
            view.observe(\.canGoBack) { [weak self] web, _ in Task { @MainActor in self?.canGoBack = web.canGoBack } },
            view.observe(\.canGoForward) { [weak self] web, _ in Task { @MainActor in self?.canGoForward = web.canGoForward } },
            view.observe(\.isLoading) { [weak self] web, _ in Task { @MainActor in self?.loading = web.isLoading } },
        ]
        view.load(URLRequest(url: start))
    }

    /// A link meant for a new window or tab opens here instead.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if navigationAction.targetFrame == nil { webView.load(navigationAction.request) }
        return nil
    }
}

private struct WebViewHost: NSViewRepresentable {
    let view: WKWebView
    func makeNSView(context: Context) -> WKWebView { view }
    func updateNSView(_ nsView: WKWebView, context: Context) {}
}

/// A tab site in a window beside the mixer, searched for the open song.
struct WebTabWindow: View {
    @StateObject private var page: WebPage

    init(start: URL) { _page = StateObject(wrappedValue: WebPage(start)) }

    var body: some View {
        WebViewHost(view: page.view)
            .navigationTitle(page.title.isEmpty ? "Tab" : page.title)
            .toolbar {
                ToolbarItemGroup(placement: .navigation) {
                    Button { page.view.goBack() } label: { Label("Back", systemImage: "chevron.left") }.disabled(!page.canGoBack)
                    Button { page.view.goForward() } label: { Label("Forward", systemImage: "chevron.right") }.disabled(!page.canGoForward)
                    Button { if page.loading { page.view.stopLoading() } else { page.view.reload() } } label: {
                        Label("Reload", systemImage: page.loading ? "xmark" : "arrow.clockwise")
                    }
                }
                ToolbarItem(placement: .primaryAction) {
                    Button { if let url = page.view.url { NSWorkspace.shared.open(url) } } label: {
                        Label("Open in browser", systemImage: "safari")
                    }
                    .help("Open in browser")
                }
            }
            .frame(minWidth: 600, minHeight: 500)
    }
}
