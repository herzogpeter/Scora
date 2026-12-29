import AppKit
import WebKit
import UniformTypeIdentifiers

@main
@MainActor
final class Studio: NSObject, NSApplicationDelegate, NSWindowDelegate, WKUIDelegate, WKNavigationDelegate, WKScriptMessageHandler {
    private var window: NSWindow!
    private var web: WKWebView!
    private var engine: Process?
    private let root = FileManager.default.urls(for:.applicationSupportDirectory, in:.userDomainMask)[0]
        .appendingPathComponent("Scora/Runtime")
    private let url = URL(string: "http://127.0.0.1:8765/")!
    private let smoke = CommandLine.arguments.contains("--smoke")
    private var attempts = 0

    static func main() {
        let app = NSApplication.shared
        let controller = Studio()
        app.delegate = controller
        app.setActivationPolicy(.regular)
        app.run()
        withExtendedLifetime(controller) {}
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.appearance = NSAppearance(named: .darkAqua)
        let menu = NSMenu()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Quit Scora", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(withTitle:"",action:nil,keyEquivalent:"").submenu = appMenu
        let file = NSMenu(title: "File")
        file.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        menu.addItem(withTitle:"",action:nil,keyEquivalent:"").submenu = file
        let edit = NSMenu(title: "Edit")
        for (name,key) in [("Cut","x"),("Copy","c"),("Paste","v"),("Select All","a")] {
            let action = name == "Select All" ? "selectAll:" : name.lowercased() + ":"
            edit.addItem(withTitle: name, action: Selector(action), keyEquivalent: key)
        }
        menu.addItem(withTitle:"",action:nil,keyEquivalent:"").submenu = edit
        NSApp.mainMenu = menu
        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1440, height: 900)
        let size = NSSize(width: min(1520,screen.width-24),height:min(960,screen.height-50))
        window = NSWindow(contentRect: NSRect(origin:.zero,size:size),styleMask:[.titled,.resizable,.closable,.miniaturizable],backing:.buffered,defer:false)
        window.delegate = self
        window.title = "Scora"
        window.contentMinSize = NSSize(width: 930, height: 685)
        window.backgroundColor = NSColor(calibratedWhite:0.09, alpha:1)
        window.center()
        window.setFrameAutosaveName("Scora Workspace")
        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = []
        config.userContentController.add(self, name: "scoraExport")
        web = WKWebView(frame:window.contentView!.bounds,configuration:config)
        web.underPageBackgroundColor = window.backgroundColor
        web.uiDelegate = self
        web.navigationDelegate = self
        window.contentView = web
        web.loadHTMLString("<body style='background:#16171c;color:#b4a0ff;display:grid;place-content:center;font:36px Georgia'>Scora</body>",baseURL:nil)
        window.makeKeyAndOrderFront(nil)
        if !smoke { NSApp.activate(ignoringOtherApps:true) }
        probe()
    }

    private func fail(_ message:String) {
        if smoke { print(message); exit(1) }
        let alert = NSAlert()
        alert.messageText = "Scora could not open"
        alert.informativeText = message
        alert.runModal()
        NSApp.terminate(nil)
    }

    private func probe() {
        var request = URLRequest(url:url.appendingPathComponent("api/projects"), cachePolicy:.reloadIgnoringLocalCacheData)
        request.timeoutInterval = 1
        URLSession.shared.dataTask(with:request) { [weak self] data, _, _ in
            let ok = data.flatMap { try? JSONSerialization.jsonObject(with:$0) as? [String:Any] }?["items"] != nil
            DispatchQueue.main.async {
                guard let self = self else { return }
                if ok {
                    self.web.load(URLRequest(url:self.url))
                    return
                }
                if self.engine == nil {
                    let task = Process()
                    task.executableURL = self.root.appendingPathComponent(".venv/bin/python")
                    task.arguments = ["-m","server"]
                    task.currentDirectoryURL = self.root
                    var env = ProcessInfo.processInfo.environment
                    env["SCORA_PORT"] = "8765"
                    env["PYTHONNOUSERSITE"] = "1"
                    task.environment = env
                    do { try task.run(); self.engine = task }
                    catch { self.fail("Run setup.sh from the project folder to install the local engine."); return }
                }
                self.attempts += 1
                if self.attempts > 160 || self.engine?.isRunning == false {
                    self.fail("The local engine could not start. Check port 8765 and run setup.sh.")
                    return
                }
                DispatchQueue.main.asyncAfter(deadline:.now()+0.25){ self.probe() }
            }
        }.resume()
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.allowedContentTypes = [.audio,.movie,.json,.xml] +
            ["musicxml","mxl"].compactMap { UTType(filenameExtension: $0) }
        panel.beginSheetModal(for:window) { choice in completionHandler(choice == .OK ? panel.urls : nil) }
    }

    func userContentController(_ userContentController:WKUserContentController,didReceive message:WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.frameInfo.securityOrigin.host == "127.0.0.1",
            message.frameInfo.securityOrigin.port == 8765,
            let body = message.body as? [String:String], let name = body["name"],
            ["mid","ly","musicxml","txt","pdf","json"].contains((name as NSString).pathExtension),
            let payload = body["payload"], let data = Data(base64Encoded:payload) else { return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = (name as NSString).lastPathComponent
        panel.beginSheetModal(for:window) { choice in
            guard choice == .OK, let location = panel.url else { return }
            do { try data.write(to:location,options:.atomic) }
            catch { NSAlert(error:error).runModal() }
        }
    }

    func webView(_ webView:WKWebView, createWebViewWith configuration:WKWebViewConfiguration, for action:WKNavigationAction, windowFeatures:WKWindowFeatures) -> WKWebView? {
        if let destination = action.request.url, destination.scheme == "https" { NSWorkspace.shared.open(destination) }
        return nil
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard smoke,webView.url?.host=="127.0.0.1" else { return }
        DispatchQueue.main.asyncAfter(deadline:.now()+2) {
            let check = """
                (() => {
                  const c = document.querySelector('.chart-area canvas')
                  const score = document.querySelector('.engraving')?.textContent.length
                  if (!c || !score) return false
                  const rgba = c.getContext('2d').getImageData(0,0,c.width,c.height).data
                  return rgba.some((v,i)=>i%4===0 && v>48)
                })()
                """
            webView.evaluateJavaScript(check) { ok, error in
                print("Rendered score and spectrum", ok ?? false, error?.localizedDescription ?? "")
                let passed = ok as? Bool == true
                webView.takeSnapshot(with:nil) { image,_ in
                    if let bitmap = image?.tiffRepresentation.flatMap({NSBitmapImageRep(data:$0)}),
                       let data = bitmap.representation(using:.png,properties:[:]) {
                        try? data.write(to:URL(fileURLWithPath:"/tmp/scora-mac.png"))
                    }
                    if !passed { self.engine?.terminate(); exit(1) }
                    NSApp.terminate(nil)
                }
            }
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        NSApp.terminate(nil)
        return false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let web = web, !smoke else { return .terminateNow }
        web.evaluateJavaScript("Boolean(window.__scoraDirty)") { result, _ in
            if result as? Bool == true {
                let alert = NSAlert()
                alert.messageText = "Discard unsaved ensemble changes?"
                alert.informativeText = "Return to the editor to save your score before quitting."
                alert.addButton(withTitle: "Return to editor")
                alert.addButton(withTitle: "Discard and quit")
                sender.reply(toApplicationShouldTerminate: alert.runModal() == .alertSecondButtonReturn)
            } else {
                sender.reply(toApplicationShouldTerminate: true)
            }
        }
        return .terminateLater
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication) -> Bool { true }
    func applicationWillTerminate(_ notification:Notification) {
        if let task=engine, task.isRunning { task.terminate() }
    }
}
