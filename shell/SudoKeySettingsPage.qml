// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Io
import "settings"
import "SudoText.js" as Copy

Column {
    id: page
    property bool sudoKeyInstalled: SudoKeySupport.installed
    property bool showRules: false
    property bool showMap: false
    property string mapText: ""
    readonly property string hideLabel: qsTranslate("SudoKeySettingsPage", "Hide")
    spacing: 20
    component Details: TextEdit {
        width: parent.width
        bottomPadding: 14
        readOnly: true
        selectByMouse: true
        textFormat: TextEdit.PlainText
        wrapMode: TextEdit.Wrap
        color: SettingsTheme.ink
        font.family: SettingsTheme.fontFamily
        font.pixelSize: 13
    }
    Process {
        id: mapReader
        command: ["limma", "map"]
        stdout: StdioCollector {
            onStreamFinished: if (page.showMap)
                page.mapText = text.trim()
        }
    }
    SettingsCard {
        width: parent.width
        title: qsTranslate("SudoKeySettingsPage", "System rules")
        SettingsRow {
            objectName: "settings-rules-example"
            separator: !page.showRules
            controlWidth: 180
            width: parent.width
            title: qsTranslate("SudoKeySettingsPage", "Rules template")
            explanation: qsTranslate("SudoKeySettingsPage", "You can copy these rules into your custom instructions. LIMMA leaves your configuration unchanged.")
            control: SettingsButton {
                text: page.showRules ? page.hideLabel : qsTranslate("SudoKeySettingsPage", "Show rules")
                onClicked: page.showRules = !page.showRules
            }
        }
        Details {
            objectName: "settings-rules-text"
            visible: page.showRules
            text: qsTranslate("SudoKeySettingsPage", "Ask before changing my settings. Use limma map to check who manages each file. Use limma settings to change desktop preferences. Leave my personal configuration files untouched.")
        }
        SettingsRow {
            objectName: "settings-system-map"
            separator: !page.showMap
            controlWidth: 180
            width: parent.width
            title: qsTranslate("SudoKeySettingsPage", "System map")
            explanation: qsTranslate("SudoKeySettingsPage", "Run limma map to see the expected locations and owners of desktop files.")
            control: SettingsButton {
                text: page.showMap ? page.hideLabel : qsTranslate("SudoKeySettingsPage", "Open map")
                onClicked: {
                    page.showMap = !page.showMap;
                    page.mapText = "";
                    mapReader.running = page.showMap;
                }
            }
        }
        Details {
            objectName: "settings-map-text"
            visible: page.showMap
            text: page.mapText || (mapReader.running ? "…" : qsTranslate("SudoKeySettingsPage", "Could not load the map. Try running limma map in a terminal."))
        }
    }
    SettingsCard {
        width: parent.width
        visible: page.sudoKeyInstalled
        title: qsTranslate("SudoKeySettingsPage", "Sudo key")
        SettingsRow {
            objectName: "settings-sudo-key"
            width: parent.width
            title: qsTranslate("SudoKeySettingsPage", "Sudo key")
            explanation: Copy.keySettings()
            unavailable: !SudoKeySupport.backend || !SudoKeySupport.backend.connected
            controlWidth: 190
            control: SettingsButton {
                text: Copy.keyReview()
                onClicked: SudoKeySupport.warningRequested = true
            }
        }
        SettingsRow {
            objectName: "settings-sudo-turn-reporting"
            width: parent.width
            title: qsTranslate("SudoKeySettingsPage", "Turn reporting")
            explanation: qsTranslate("SudoKeySettingsPage", "A turn limit is available only when the program reports completed turns. Otherwise, you can choose a time limit.")
        }
    }
}
