// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell

FloatingWindow {
    id: window
    readonly property string windowAppId: "limma-report"
    readonly property bool identified: Translation.identify(viewObject.Window.window, windowAppId)
    required property var controller
    property bool loadWallpaper: true
    readonly property alias view: viewObject
    title: qsTranslate("ReportWindow", "Report a problem")
    implicitWidth: Math.min(720, screen ? screen.width - 48 : 720)
    implicitHeight: Math.min(700, screen ? screen.height - 120 : 700)
    minimumSize: Qt.size(Math.min(480, implicitWidth), Math.min(420, implicitHeight))
    color: "transparent"
    function present(): void {
        WindowPresenter.present(window, windowAppId);
        viewObject.takeFocus();
    }
    WallpaperSource {
        id: wallpaper
        enabled: window.loadWallpaper
        outputWidth: window.width
        outputHeight: window.height
        outputScale: window.devicePixelRatio
        outputName: window.screen?.name ?? ""
        variant: "sharp"
    }
    ReportView {
        id: viewObject
        anchors.fill: parent
        controller: window.controller
        wallpaperTexture: wallpaper.texture
        dpr: window.devicePixelRatio
        onCloseRequested: window.controller.close()
    }
}
