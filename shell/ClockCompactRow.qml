// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick

// The clock island's line (docs/mockups/liquid-glass/clock.js paint()): the time, then the
// short date a step dimmer, no separator dot; at the right end one accent dot while there are
// notifications, or the moon while Do not disturb is on. Drawn by the bar island and by the
// panel (whose closed state is the island, pixel for pixel), under and on the glass.
// `naturalWidth` is the island's one width all year: the widest weekday/day/month line.
Item {
    id: line
    required property string time
    required property string date
    readonly property bool showSeconds: SettingsBridge.values.find(row => row.key === "bar.clock_seconds_closed")?.value ?? false
    property bool dnd: false
    property int notificationCount: 0
    property color ink: LiquidPalette.inkOnDark
    property color dim: LiquidPalette.dimOnDark
    property color accent: LiquidPalette.accentOnDark
    readonly property alias dateLabel: dateLabel
    // Reading .font makes the bindings follow the font (a method call alone is not tracked,
    // and the first evaluation may see the default font).
    readonly property real timeAdvance: {
        void timeMetrics.font;
        if (SettingsBridge.values.find(row => row.key === "bar.clock_24_hour")?.value ?? true)
            return timeMetrics.advanceWidth(line.showSeconds ? "00:00:00" : "00:00");
        let widest = 0;
        for (let hour = 0; hour < 24; ++hour)
            widest = Math.max(widest, timeMetrics.advanceWidth(new Date(2026, 0, 1, hour, 0).toLocaleTimeString(Qt.locale(), line.showSeconds ? "h:mm:ss AP" : "h:mm AP")));
        return widest;
    }
    readonly property real widestDate: {
        void dateMetrics.font;
        let widest = 0;
        for (let month = 0; month < 12; ++month)
            for (let day = 0; day < 7; ++day)
                widest = Math.max(widest, dateMetrics.advanceWidth(Qt.locale().dayName(day, Locale.ShortFormat) + " 30 " + Qt.locale().monthName(month, Locale.ShortFormat)));
        return widest;
    }
    // clock.js measureIsland(): 18 + time + 12 + widest date + 12 + indicator 12 + 18.
    readonly property int naturalWidth: Math.ceil(18 + timeAdvance + 12 + widestDate + 12 + 12 + 18)
    readonly property int compactWidth: Math.ceil(timeAdvance + 44)
    readonly property int minimumWidth: Math.ceil(timeAdvance + 26)
    readonly property bool compact: width < naturalWidth
    readonly property bool marked: dnd || notificationCount > 0
    // Below the minimum readable size, put the period and indicator beneath
    // hours and minutes. The full time remains available in the panel.
    readonly property bool stacked: compact && width < Math.ceil(timeAdvance * 9 / 13) + 8 + (marked ? 18 : 0)
    readonly property string shownTime: stacked ? time.split(" ")[0].split(":").slice(0, 2).join(":") : time
    readonly property string period: stacked && time.includes(" ") ? time.slice(time.indexOf(" ") + 1) : ""
    readonly property int indicatorX: stacked ? (period ? width - 14 : (width - 13) / 2) : width - (compact ? 18 : 30)
    readonly property int indicatorY: stacked ? 19 : 11
    height: Metrics.islandHeight
    FontMetrics {
        id: timeMetrics
        font: timeLabel.font
    }
    FontMetrics {
        id: dateMetrics
        font: dateLabel.font
    }
    Text {
        id: timeLabel
        x: line.stacked ? 1 : line.compact ? 4 : 18
        y: .5
        width: line.stacked ? Math.max(0, line.width - 2) : line.compact ? Math.max(0, line.width - 8 - (line.marked ? 18 : 0)) : implicitWidth
        height: line.stacked && (line.marked || line.period) ? 20 : parent.height
        clip: line.stacked
        horizontalAlignment: line.compact ? Text.AlignHCenter : Text.AlignLeft
        fontSizeMode: Text.HorizontalFit
        minimumPixelSize: 9
        verticalAlignment: Text.AlignVCenter
        text: line.shownTime
        textFormat: Text.PlainText
        font.family: ShellPalette.uiFont
        font.pixelSize: 13
        font.weight: Font.DemiBold
        color: line.ink
    }
    Text {
        visible: line.period !== ""
        x: 1
        y: 18
        width: Math.max(0, line.width - (line.marked ? 15 : 2))
        height: 14
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        text: line.period
        textFormat: Text.PlainText
        font.family: ShellPalette.uiFont
        font.pixelSize: 9
        elide: Text.ElideRight
        color: line.dim
    }
    Text {
        id: dateLabel
        visible: !line.compact
        x: 18 + line.timeAdvance + 12
        y: .5
        height: parent.height
        verticalAlignment: Text.AlignVCenter
        text: line.date
        textFormat: Text.PlainText
        font.family: ShellPalette.uiFont
        font.pixelSize: 12
        font.weight: Font.Medium
        color: line.dim
    }
    SymbolIcon {
        id: moon
        x: line.indicatorX
        y: line.indicatorY
        width: 13
        height: 13
        name: "weather-clear-night-symbolic"
        ink: line.dim
        visible: line.dnd && found
    }
    // Without the icon theme (tests, a bare system): the moon glyph of the old island.
    Text {
        x: line.indicatorX
        y: line.indicatorY - 11
        width: 13
        height: parent.height
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        visible: line.dnd && !moon.found
        text: "☾"
        textFormat: Text.PlainText
        font.pixelSize: 13
        color: line.dim
    }
    // clock.js: a dot of radius 2.8 at (width − 24, 18); whole pixels keep it round.
    Rectangle {
        x: line.indicatorX + 3
        y: line.indicatorY + 4
        width: 6
        height: 6
        radius: 3
        antialiasing: true
        color: line.accent
        visible: !line.dnd && line.notificationCount > 0
    }
}
