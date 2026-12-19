// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Io
import "settings"

Column {
    id: root
    property var sudoSupport: SudoKeySupport
    property var snapshot: ({})
    property bool pending: false
    property bool available: false
    property string message: ""
    property string sudoMessage: ""
    property string pendingKey: ""
    property string reply: ""
    property bool revoking: false
    readonly property var portals: available ? snapshot.portals : ({})
    readonly property var sudoBackend: sudoSupport ? sudoSupport.backend : null
    signal lockRequested
    spacing: 16

    function run(command, mutation) {
        if (pending)
            return;
        pending = true;
        revoking = mutation;
        reply = "";
        message = "";
        helper.completed = false;
        helper.command = command;
        helper.running = true;
    }
    function refresh() {
        run(["limma-settings-privacy", "status", "--json"], false);
    }
    function revokePortal(row) {
        if (!available || pending || row.can_revoke !== true || !portals.rows.some(grant => grant.can_revoke === true && grant.table === row.table && grant.id === row.id && grant.app === row.app))
            return;
        run(["limma-settings-privacy", "revoke-portal", row.table, row.id, row.app, "--json"], true);
    }
    function valid(result) {
        return result && result.schema_version === 1 && result.status === "ready" && result.encryption && Array.isArray(result.encryption.mounts) && result.portals && Array.isArray(result.portals.rows) && Array.isArray(result.portals.unavailable) && ["encrypted", "unencrypted", "mixed", "unavailable"].includes(result.encryption.state) && ["ready", "partial", "unavailable"].includes(result.portals.state) && result.lock && ["ready", "unavailable"].includes(result.lock.state) && (result.lock.state !== "ready" || (Number.isInteger(result.lock.delay) && result.lock.delay >= 0)) && result.reports && typeof result.reports.saved === "string" && result.portals.rows.every(row => typeof row.table === "string" && typeof row.id === "string" && typeof row.app === "string" && Array.isArray(row.permissions) && row.permissions.every(permission => typeof permission === "string") && typeof row.can_revoke === "boolean");
    }
    function failed() {
        available = false;
        snapshot = ({});
        pending = false;
        message = qsTranslate("SettingsPrivacyPage", "Privacy status could not be confirmed. Retry to read it again.");
    }
    function encryptionText(value) {
        return ({
                encrypted: qsTranslate("SettingsPrivacyPage", "Encrypted"),
                unencrypted: qsTranslate("SettingsPrivacyPage", "Not encrypted"),
                mixed: qsTranslate("SettingsPrivacyPage", "Partly encrypted")
            })[value] || qsTranslate("SettingsPrivacyPage", "Unavailable");
    }
    function lockText() {
        if (!available || snapshot.lock.state !== "ready" || !Number.isInteger(snapshot.lock.delay) || snapshot.lock.delay < 0)
            return qsTranslate("SettingsPrivacyPage", "Unavailable");
        return snapshot.lock.delay === 0 ? qsTranslate("SettingsPrivacyPage", "Automatic lock delay is disabled.") : Translation.englishPlural(qsTranslate("SettingsPrivacyPage", "Automatic lock delay: %n second(s).", "", snapshot.lock.delay), snapshot.lock.delay);
    }
    Component.onCompleted: refresh()
    Process {
        id: helper
        property bool completed: false
        stdout: StdioCollector {
            onStreamFinished: root.reply = text
        }
        onRunningChanged: if (!running)
            Qt.callLater(function () {
                if (!helper.completed)
                    root.failed();
            })
        onExited: code => {
            completed = true;
            try {
                const result = JSON.parse(root.reply);
                if (code !== 0 || !root.valid(result))
                    throw new Error();
                root.snapshot = result;
                root.available = true;
                root.pending = false;
                if (root.revoking) {
                    root.message = result.operation === "revoked" ? qsTranslate("SettingsPrivacyPage", "Remembered permission revoked. Active sessions are not stopped.") : qsTranslate("SettingsPrivacyPage", "Permission revocation could not be confirmed.");
                }
            } catch (_) {
                root.failed();
            }
        }
    }
    QtObject {
        id: keyActions
        readonly property bool connected: !!root.sudoBackend && root.sudoBackend.connected
        readonly property var keys: connected ? root.sudoBackend.keys : []
        function revoke(id) {
            if (!connected || root.pendingKey !== "")
                return;
            root.pendingKey = String(id);
            root.sudoMessage = qsTranslate("SettingsPrivacyPage", "Waiting for sudo key revocation.");
            keyTimer.restart();
            root.sudoBackend.revoke(id);
        }
        onKeysChanged: {
            if (root.pendingKey !== "" && !keys.some(key => String(key.id) === root.pendingKey)) {
                keyTimer.stop();
                root.pendingKey = "";
                root.sudoMessage = connected ? qsTranslate("SettingsPrivacyPage", "Sudo key revoked.") : qsTranslate("SettingsPrivacyPage", "Sudo key revocation could not be confirmed.");
            }
        }
    }
    Timer {
        id: keyTimer
        interval: 5000
        onTriggered: {
            root.pendingKey = "";
            root.sudoMessage = qsTranslate("SettingsPrivacyPage", "Sudo key revocation could not be confirmed.");
        }
    }
    SettingsCard {
        width: parent.width
        title: qsTranslate("SettingsPrivacyPage", "Privacy status")
        SettingsRow {
            width: parent.width
            title: root.pending ? qsTranslate("SettingsPrivacyPage", "Reading privacy status…") : root.available ? qsTranslate("SettingsPrivacyPage", "Privacy status loaded") : qsTranslate("SettingsPrivacyPage", "Unavailable")
            explanation: root.message
            busy: root.pending
            control: Component {
                SettingsButton {
                    objectName: "privacy-refresh"
                    text: root.available ? qsTranslate("SettingsPrivacyPage", "Refresh") : qsTranslate("SettingsPrivacyPage", "Retry")
                    onClicked: root.refresh()
                }
            }
        }
    }
    SettingsCard {
        width: parent.width
        objectName: "settings-privacy-encryption"
        title: qsTranslate("SettingsPrivacyPage", "Disk encryption")
        SettingsRow {
            width: parent.width
            controlWidth: 0
            title: qsTranslate("SettingsPrivacyPage", "System and home storage")
            explanation: root.encryptionText(root.available ? root.snapshot.encryption.state : "unavailable")
        }
        Repeater {
            model: root.available ? root.snapshot.encryption.mounts : []
            SettingsRow {
                required property var modelData
                width: parent.width
                controlWidth: 0
                title: modelData.mount
                explanation: root.encryptionText(modelData.state)
            }
        }
    }
    SettingsCard {
        width: parent.width
        objectName: "settings-privacy-sudo"
        title: qsTranslate("SettingsPrivacyPage", "Sudo key")
        SettingsRow {
            width: parent.width
            controlWidth: 0
            title: root.sudoSupport && root.sudoSupport.installed ? qsTranslate("SettingsPrivacyPage", "Package installed") : qsTranslate("SettingsPrivacyPage", "Package not installed")
            explanation: !root.sudoSupport || !root.sudoSupport.installed ? "" : !keyActions.connected ? qsTranslate("SettingsPrivacyPage", "Sudo service unavailable.") : keyActions.keys.length === 0 ? qsTranslate("SettingsPrivacyPage", "No active sudo keys.") : qsTranslate("SettingsPrivacyPage", "Select a key to revoke it.")
            errorText: root.sudoMessage
        }
        SudoKeyIndicator {
            width: parent.width
            backend: keyActions
            installed: !!root.sudoSupport && root.sudoSupport.installed
            enabled: root.pendingKey === ""
        }
    }
    SettingsCard {
        width: parent.width
        objectName: "settings-privacy-portals"
        title: qsTranslate("SettingsPrivacyPage", "Portal permissions")
        SettingsRow {
            width: parent.width
            controlWidth: 0
            title: qsTranslate("SettingsPrivacyPage", "Remembered application permissions")
            explanation: qsTranslate("SettingsPrivacyPage", "These are remembered portal grants, not a complete list of application access or active screen captures. Revoking a grant does not stop active sessions.")
        }
        SettingsRow {
            width: parent.width
            controlWidth: 0
            title: root.portals.state === "ready" ? root.portals.rows.length === 0 ? qsTranslate("SettingsPrivacyPage", "No remembered portal decisions.") : qsTranslate("SettingsPrivacyPage", "Remembered portal decisions") : root.portals.state === "partial" ? qsTranslate("SettingsPrivacyPage", "Some portal permissions are unavailable.") : qsTranslate("SettingsPrivacyPage", "Unavailable")
            explanation: root.portals.state === "partial" || root.portals.state === "unavailable" ? qsTranslate("SettingsPrivacyPage", "Unavailable permissions must not be treated as denied.") : ""
        }
        Repeater {
            model: root.portals.rows || []
            SettingsRow {
                id: portalRow
                required property var modelData
                width: parent.width
                title: modelData.app || qsTranslate("SettingsPrivacyPage", "Unidentified application")
                explanation: "" + modelData.table + " · " + modelData.permissions.join(", ")
                busy: root.pending
                control: Component {
                    SettingsButton {
                        objectName: "privacy-portal-revoke"
                        text: qsTranslate("SettingsPrivacyPage", "Revoke")
                        visible: portalRow.modelData.can_revoke === true
                        onClicked: root.revokePortal(portalRow.modelData)
                    }
                }
            }
        }
    }
    SettingsCard {
        width: parent.width
        objectName: "settings-privacy-lock"
        title: qsTranslate("SettingsPrivacyPage", "Lock & Login")
        SettingsRow {
            width: parent.width
            title: qsTranslate("SettingsPrivacyPage", "Lock screen delay")
            explanation: root.lockText()
            control: Component {
                SettingsButton {
                    objectName: "privacy-lock"
                    text: qsTranslate("SettingsPrivacyPage", "Lock & Login")
                    onClicked: root.lockRequested()
                }
            }
        }
    }
    SettingsCard {
        width: parent.width
        objectName: "settings-privacy-reports"
        title: qsTranslate("SettingsPrivacyPage", "Crash and report data")
        SettingsRow {
            width: parent.width
            controlWidth: 0
            title: qsTranslate("SettingsPrivacyPage", "Saved reports")
            explanation: root.available ? root.snapshot.reports.saved : qsTranslate("SettingsPrivacyPage", "Unavailable")
        }
        SettingsRow {
            width: parent.width
            controlWidth: 0
            title: qsTranslate("SettingsPrivacyPage", "Temporary shell diagnostics")
            explanation: root.available && root.snapshot.reports.runtime ? root.snapshot.reports.runtime : qsTranslate("SettingsPrivacyPage", "Unavailable")
        }
        SettingsRow {
            width: parent.width
            controlWidth: 0
            title: qsTranslate("SettingsPrivacyPage", "System journal")
            explanation: qsTranslate("SettingsPrivacyPage", "Shell and service errors are in the system journal (limma-shell.service and lili.service). This page does not collect or upload reports.")
        }
    }
}
