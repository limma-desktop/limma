// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick
import LIMMA.I18n
import QtTest
import Quickshell

ShellRoot {
    SettingsStoragePage {
        id: page
        width: 780
    }
    TestCase {
        name: "SettingsStoragePage"
        when: true
        function checkActions(width) {
            page.width = width;
            for (const name of ["disks", "inspection", "trash", "logs"]) {
                const row = findChild(page, "settings-storage-" + name);
                const labels = row.children.find(item => item instanceof Column);
                const button = row.controlItem;
                labels.forceLayout();
                const pos = button.mapToItem(row, 0, 0);
                verify(labels.height > 0 && button.width > 0 && button.height > 0, name);
                verify(pos.x >= 0 && pos.x + button.width <= row.width, name);
                verify(pos.y >= 0 && pos.y + button.height <= row.height, name);
                verify(labels.x + labels.width <= pos.x || labels.y + labels.height <= pos.y, name + " at " + width);
            }
        }
        function test_preview_contract() {
            const mode = Quickshell.env("STORAGE_FIXTURE_MODE");
            if (mode === "missing") {
                tryCompare(page, "message", "Storage information could not be opened. Try again.");
                compare(page.pending, false);
                return;
            }
            tryVerify(() => !page.pending && page.inventory.filesystems.length === 2);
            // A 556 px settings panel leaves 256 px for the page after navigation and margins.
            checkActions(256);
            checkActions(224);
            checkActions(780);
            compare(findChild(page, "settings-storage-snapshots").controlItem, null);
            compare(findChild(page, "settings-storage-snapshots").explanation, "Unavailable");
            const inspection = findChild(page, "settings-storage-inspection");
            compare(inspection.explanation, mode === "generic" ? "Authenticate to inspect system logs." : "Authenticate to inspect the package cache and system logs.");
            compare(page.inventory.filesystems[1].shared_with, "/");
            const logs = findChild(page, "settings-storage-logs");
            compare(logs.explanation, Qt.locale().formattedDataSize(3 * 1024 ** 3, 1));
            compare(page.summarySize(null), "Unknown");
            compare(page.summarySize(100), "100 B");
            compare(page.summarySize(1024 ** 4), Qt.locale().formattedDataSize(1024 ** 4, 1));
            verify(page.bytes(3 * 1024 ** 3) !== logs.explanation);
            if (mode === "generic") {
                const cache = findChild(page, "settings-storage-cache");
                compare(cache.controlItem, null);
                compare(cache.explanation, "Unavailable");
                verify(findChild(page, "settings-storage-trash").controlItem !== null);
                verify(findChild(page, "settings-storage-logs").controlItem !== null);
                page.requestPreview("cache");
                compare(page.pending, false);
                return;
            }
            page.confirmPreview();
            page.requestPreview("snapshots");
            compare(page.pending, false);
            compare(page.inventory.categories.trash.bytes, 100);
            page.refresh(true);
            tryCompare(page, "pending", false);
            compare(page.inventory.categories.trash.bytes, 100);
            compare(page.inventory.categories.snapshots.bytes, null);
            compare(page.inventory.categories.cache.bytes, 200);
            findChild(page, "settings-storage-trash").controlItem.clicked();
            page.requestPreview("cache"); // Duplicate input while pending is ignored.
            tryVerify(() => page.preview !== null);
            compare(page.preview.entries.length, 20000);
            compare(page.unsharedBytes(page.preview), "At least 50 B; 1 file unknown");
            compare(page.unsharedBytes({
                reclaimable_bytes: 100
            }), "100 B");
            compare(page.unsharedBytes({
                reclaimable_bytes: null
            }), "Unknown");
            const entries = findChild(page, "settings-storage-preview-entries");
            tryCompare(entries, "count", 20000);
            verify(entries.height <= 320 && entries.height > 0);
            verify(entries.contentItem.children.length < 100);
            entries.positionViewAtIndex(19999, ListView.End);
            tryVerify(() => entries.itemAtIndex(19999) !== null);
            compare(entries.itemAtIndex(19999).modelData.path, "/fixture/trash/19999");
            verify(entries.contentItem.children.length < 100);
            compare(page.preview.entries[1].path, "/fixture/trash/line\nbreak<literal>");
            findChild(page, "storage-cancel").clicked();
            compare(page.preview, null);
            page.confirmPreview();
            page.requestPreview("cache");
            tryVerify(() => page.preview !== null);
            findChild(page, "storage-confirm").clicked();
            page.confirmPreview();
            tryVerify(() => !page.pending && page.message.startsWith("Fixture cleaned."));
            compare(page.preview, null);
            compare(page.inventory.filesystems.length, 2);
            compare(page.inventory.categories.trash.bytes, 99);
            page.requestPreview("logs");
            tryVerify(() => page.preview !== null);
            page.refresh(false);
            compare(page.preview, null);
            tryCompare(page, "pending", false);
            page.requestPreview("logs");
            tryVerify(() => page.preview !== null);
            page.confirmPreview(); // Backend rejects stale inventory.
            tryCompare(page, "message", "Fixture stale preview.");
            compare(page.preview, null);
            page.requestPreview("logs");
            tryVerify(() => page.preview !== null);
            page.confirmPreview(); // A partial cleanup must retain the backend disclosure.
            tryCompare(page, "message", "Cleanup stopped after removing 1 entries. Preview again.");
            compare(page.preview, null);
            page.requestPreview("trash"); // Malformed preview cannot enable deletion.
            tryCompare(page, "message", "Storage could not be confirmed. Refresh and preview again.");
            compare(page.preview, null);
            page.requestPreview("cache"); // Authentication cancelled.
            tryCompare(page, "message", "Authentication was cancelled. Preview again to continue.");
            compare(page.preview, null);
            page.requestPreview("trash");
            tryVerify(() => page.preview !== null);
            page.confirmPreview();
            tryVerify(() => !page.pending && page.message.startsWith("Fixture cleaned."));
            compare(page.preview, null);
            compare(page.inventory.filesystems.length, 2);
            compare(page.inventory.categories.trash.bytes, 98);
            page.requestPreview("logs"); // Nonzero status without a valid error remains generic.
            tryCompare(page, "message", "Storage could not be confirmed. Refresh and preview again.");
            compare(page.preview, null);
        }
        onCompletedChanged: if (completed)
            console.log("STORAGE_PAGE_RESULT " + qtest_results.passCount + " " + qtest_results.failCount)
    }
}
