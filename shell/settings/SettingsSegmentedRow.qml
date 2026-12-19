// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick

SettingsRow {
    id: root
    property var options: []
    formatValue: value => root.options.find(option => option.value === value)?.label || String(value)
    controlWidth: 230
    control: Component {
        Item {
            id: group
            readonly property bool vertical: width < root.controlWidth
            readonly property int buttonHeight: 30
            readonly property int rows: vertical ? root.options.length : 1
            implicitHeight: 8 + rows * buttonHeight + 2 * (rows - 1)
            Rectangle {
                antialiasing: true
                x: 0
                y: 0
                width: parent.width
                height: parent.height
                z: -1
                radius: 12
                color: SettingsTheme.drop
                border.color: SettingsTheme.rim
            }
            Repeater {
                model: root.options
                SettingsButton {
                    id: segment
                    required property var modelData
                    required property int index
                    width: group.vertical ? group.width - 8 : (group.width - 8 - 2 * (root.options.length - 1)) / root.options.length
                    x: group.vertical ? 4 : 4 + index * (width + 2)
                    y: group.vertical ? 4 + index * (height + 2) : 4
                    text: modelData.label
                    font.pixelSize: 13
                    padding: 6
                    implicitHeight: group.buttonHeight
                    contentItem: Text {
                        textFormat: Text.PlainText
                        text: segment.text
                        font: segment.font
                        color: root.value === segment.modelData.value ? SettingsTheme.accentText : SettingsTheme.dim
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        elide: Text.ElideRight
                    }
                    Accessible.name: root.title + ": " + text
                    Accessible.role: Accessible.RadioButton
                    Accessible.checked: root.value === modelData.value
                    onClicked: root.requestValue(modelData.value)
                    background: Rectangle {
                        antialiasing: true
                        radius: 9
                        color: root.value === segment.modelData.value ? SettingsTheme.accent : "transparent"
                        border.width: parent.activeFocus ? 2 : 0
                        border.color: parent.activeFocus ? SettingsTheme.accentInk : SettingsTheme.rim
                    }
                }
            }
        }
    }
}
