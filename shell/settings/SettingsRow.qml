// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls

Item {
    id: root
    property string title: ""
    property string explanation: ""
    // A core-backed row opts in with a catalog and key; other rows keep their own values.
    property var catalog: null
    property string settingKey: ""
    property var fallbackValue
    readonly property var catalogRow: catalog && settingKey ? catalog.row(settingKey) : null
    property var value: catalogRow ? catalogRow.value : fallbackValue
    property var defaultValue: catalogRow ? catalogRow.default : fallbackValue
    objectName: settingKey ? "setting-" + settingKey : ""
    property var formatValue: value => String(value)
    property bool managed: false
    property bool unavailable: !!catalog && !!settingKey && (!catalogRow || catalogRow.editable === false)
    property bool busy: !!catalog && !!catalog.writing
    property string errorText: ""
    property bool separator: true
    readonly property bool editable: !managed && !unavailable && !busy
    readonly property bool changed: !unavailable && JSON.stringify(value) !== JSON.stringify(defaultValue)
    property Component control
    property real controlWidth: 150
    readonly property alias controlItem: editor.item
    readonly property alias resetItem: reset
    signal valueRequested(var value)
    onValueRequested: next => {
        if (catalog && settingKey)
            catalog.set(settingKey, String(next));
    }
    onResetRequested: {
        if (catalog && settingKey)
            catalog.reset(settingKey);
    }
    signal resetRequested
    function requestValue(next) {
        if (editable)
            valueRequested(next);
    }
    function requestReset() {
        if (editable && changed)
            resetRequested();
    }
    // Keep room for reset even before the first edit so the control stays put.
    readonly property real editorSpace: Math.max(0, width - reset.width - 8)
    readonly property real inlineLabelWidth: editorSpace - controlWidth - 18
    readonly property bool stacked: !!control && inlineLabelWidth < 120
    readonly property real editorHeight: Math.max(editor.implicitHeight, reset.height)
    implicitHeight: 26 + (stacked ? labels.implicitHeight + 10 + editorHeight : Math.max(36, labels.implicitHeight, editorHeight))
    Rectangle {
        antialiasing: true
        anchors.left: parent.left
        anchors.leftMargin: -18
        anchors.right: parent.right
        anchors.rightMargin: -16
        anchors.bottom: parent.bottom
        height: 1
        color: SettingsTheme.rim
        visible: root.separator && root.y + root.height < root.parent.height - .5
    }
    Column {
        id: labels
        x: 0
        opacity: root.managed || root.unavailable ? .4 : 1
        y: root.stacked ? 13 : Math.round((parent.height - height) / 2)
        width: root.stacked ? parent.width : Math.max(0, root.inlineLabelWidth)
        spacing: 2
        Text {
            textFormat: Text.PlainText
            width: parent.width
            text: root.title
            color: SettingsTheme.ink
            font.family: SettingsTheme.fontFamily
            font.pixelSize: 14
            font.weight: Font.Medium
            wrapMode: Text.Wrap
        }
        Text {
            textFormat: Text.PlainText
            width: parent.width
            text: root.explanation
            color: SettingsTheme.dim
            font.family: SettingsTheme.fontFamily
            font.pixelSize: 13
            visible: text !== ""
            wrapMode: Text.Wrap
        }
        Text {
            textFormat: Text.PlainText
            width: parent.width
            wrapMode: Text.Wrap
            visible: root.errorText !== "" || root.managed || root.unavailable
            text: root.errorText || (root.managed ? qsTranslate("SettingsRow", "Set by the system") : qsTranslate("SettingsRow", "Unavailable"))
            color: SettingsTheme.dim
            font.family: SettingsTheme.fontFamily
            font.pixelSize: 11
        }
    }
    Loader {
        id: editor
        x: root.stacked ? 0 : root.editorSpace - width
        anchors.verticalCenter: parent.verticalCenter
        anchors.verticalCenterOffset: root.stacked ? (labels.height + 10) / 2 : 0
        width: Math.min(root.controlWidth, root.editorSpace)
        sourceComponent: root.control
        enabled: root.editable
        opacity: enabled ? 1 : .45
    }
    SettingsButton {
        id: reset
        objectName: "reset"
        anchors.right: parent.right
        anchors.verticalCenter: editor.verticalCenter
        visible: root.changed && !root.managed && !root.unavailable
        enabled: root.editable
        text: "↺"
        padding: 0
        width: 26
        height: 26
        background: Rectangle {
            antialiasing: true
            radius: 8
            color: reset.hovered ? SettingsTheme.dropHover : "transparent"
            border.width: reset.activeFocus ? 2 : 0
            border.color: SettingsTheme.accent
        }
        font.pixelSize: 20
        ToolTip {
            id: resetTip
            visible: reset.hovered || reset.activeFocus
            text: qsTranslate("SettingsRow", "Reset to default: %1").arg(root.formatValue(root.defaultValue))
            delay: 400
            contentItem: Text {
                text: resetTip.text
                textFormat: Text.PlainText
                font.family: SettingsTheme.fontFamily
                font.pixelSize: 12
                color: SettingsTheme.tooltip
            }
            background: Rectangle {
                antialiasing: true
                color: SettingsTheme.ink
                radius: 8
                border.color: SettingsTheme.rim
            }
        }
        Accessible.name: qsTranslate("SettingsRow", "Reset %1 to default: %2").replace(/%([12])/g, (_, index) => index === "1" ? root.title : root.formatValue(root.defaultValue))
        onClicked: root.requestReset()
    }
}
