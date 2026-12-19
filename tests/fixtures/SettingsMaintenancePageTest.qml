// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick
import QtTest
import Quickshell

ShellRoot {
    SystemService {
        id: service
        live: false
        helpersEnabled: false
    }
    SettingsMaintenancePage {
        id: page
        width: 700
        page: "lock"
        service: service
    }
    SignalSpy {
        id: opened
        target: UpdateService
        signalName: "opening"
    }
    TestCase {
        name: "SettingsMaintenancePage"
        when: true
        function visibleMessage(text) {
            for (const child of page.children) {
                if (child.text === text && child.visible)
                    return true;
            }
            return false;
        }
        function test_updates_password_and_navigation() {
            const mode = Quickshell.env("MAINTENANCE_FIXTURE_MODE");
            if (mode === "missing-terminal") {
                const button = findChild(page, "settings-password");
                verify(button.controlItem !== null);
                button.controlItem.clicked();
                tryCompare(page, "message", "The password window could not be opened.");
                verify(visibleMessage(page.message));
                return;
            }
            const updates = findChild(page, "settings-check-for-updates");
            verify(updates !== null);
            verify(!updates.visible);
            const password = findChild(page, "settings-password");
            verify(password !== null);
            verify(password.visible);
            verify(password.controlItem !== null);
            password.controlItem.clicked();
            tryCompare(page, "message", "Password changed.");
            password.controlItem.clicked();
            tryCompare(page, "message", "Password not changed.");
            password.controlItem.clicked();
            tryCompare(page, "message", "The password change could not be confirmed. Check the password window.");
            page.page = "updates";
            compare(page.message, "");
            verify(updates.visible);
            verify(!password.visible);
            verify(updates.controlItem !== null);
            compare(updates.title, "Check for updates");
            updates.controlItem.clicked();
            tryCompare(opened, "count", 1);
            tryCompare(UpdateService, "storeOpened", true);
            page.page = "lock";
            verify(!updates.visible);
            verify(password.visible);
            compare(opened.count, 1);
        }
        onCompletedChanged: if (completed)
            console.log("MAINTENANCE_PAGE_RESULT " + qtest_results.passCount + " " + qtest_results.failCount)
    }
}
