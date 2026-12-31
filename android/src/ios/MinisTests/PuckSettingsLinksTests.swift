import XCTest
@testable import Minis

/// A link into the settings is taken by the shell, whichever page it names.
@MainActor
final class PuckSettingsLinksTests: XCTestCase {
    private let links = DeepLinkCoordinator.shared

    override func tearDown() async throws {
        links.pendingSettingsTarget = nil
        links.pendingRootfsManagement = false
        links.pendingLogsTab = nil
        links.showAlarmList = false
        links.pendingEnvVarCreate = nil
        _ = links.consumeFocus()
    }

    private func page(_ path: String) throws -> PuckSettingsPage? {
        DeepLinkRouter.handle(url: try XCTUnwrap(URL(string: "minis://settings" + path)), shareCoordinator: ShareCoordinator())
        return PuckSettingsPage.take(from: links)
    }

    func testEveryLinkOpensItsPageOnce() throws {
        let pages: [(String, SettingsDeepLinkTarget)] = [
            ("", .home), ("/nonsense", .home), ("/providers/x", .models), ("/usage", .usage), ("/skills", .skills), ("/soul", .soul),
            ("/memory", .memory), ("/storage", .storage), ("/mounts", .mountedFolders), ("/shared-folders", .sharedFolders),
            ("/appearance", .appearance), ("/about", .about), ("/permissions", .permissions), ("/environments", .environments),
            ("/mcp-servers", .mcpIntegrations), ("/mcp-servers/mail", .mcpServerDetail(serverId: "mail")),
        ]
        for (path, target) in pages {
            XCTAssertEqual(try page(path), .target(target), path)
            XCTAssertNil(PuckSettingsPage.take(from: links), path)
        }
        XCTAssertEqual(try page("/rootfs"), .linux)
        XCTAssertNil(PuckSettingsPage.take(from: links))
    }

    func testTheLinkToTheAlarmsOpensTheirPageOnce() throws {
        for link in ["minis://views/alarm", "nanomuse://views/alarm"] {
            DeepLinkRouter.handle(url: try XCTUnwrap(URL(string: link)), shareCoordinator: ShareCoordinator())
            XCTAssertEqual(PuckSettingsPage.take(from: links), .alarms, link)
            XCTAssertNil(PuckSettingsPage.take(from: links), link)
        }
    }

    func testWhatALinkBringsAlongStaysForThePage() throws {
        XCTAssertEqual(try page("/logs?tab=config-audit"), .target(.logs))
        XCTAssertEqual(links.pendingLogsTab, "config-audit")
        XCTAssertEqual(try page("/environments?create_key=NAME"), .target(.environments))
        XCTAssertEqual(links.pendingEnvVarCreate?.key, "NAME")
        XCTAssertEqual(try page("/background?focus=enhancedBackgroundExecution:true"), .target(.background))
        XCTAssertTrue(DeepLinkCoordinator.shouldFocus("enhancedBackgroundExecution", current: false, in: links.consumeFocus()))
    }
}
