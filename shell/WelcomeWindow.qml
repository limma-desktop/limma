// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "WhatsNewContent.js" as ReleaseContent

FloatingWindow {
    id: window
    readonly property string windowAppId: "org.limma.welcome"
    readonly property bool identified: Translation.identify(viewLoader.Window.window, windowAppId)
    property string error: ""
    property bool loadWallpaper: true
    property bool whatsNew: false
    property bool whatsNewAvailable: false
    readonly property var view: viewLoader.item
    signal dismissRequested
    signal shortcutsRequested
    signal languageRequested
    signal whatsNewRequested
    title: whatsNew ? ReleaseContent.title() : qsTranslate("WelcomeWindow", "Welcome to LIMMA")
    property size availableSize: screen ? Qt.size(Math.max(1, screen.width - 48), Math.max(1, screen.height - 120)) : Qt.size(800, 660)
    implicitWidth: Math.min(800, availableSize.width)
    implicitHeight: Math.min(660, availableSize.height)
    minimumSize: Qt.size(Math.min(560, implicitWidth), Math.min(420, implicitHeight))
    color: "transparent"
    // A floating window uses its implicit size only when first shown. Wait for
    // focus so a display change never brings a background tour to the front.
    property bool fitPending: false
    readonly property bool canFit: backingWindowVisible && viewLoader.Window.active && !minimized && !maximized && !fullscreen
    onAvailableSizeChanged: {
        fitPending = backingWindowVisible;
        Qt.callLater(fitScreen);
    }
    onCanFitChanged: if (fitPending && canFit)
        Qt.callLater(fitScreen)
    function fitScreen(): void {
        if (!fitPending || !canFit)
            return;
        fitPending = false;
        if (width <= availableSize.width && height <= availableSize.height && width >= minimumSize.width && height >= minimumSize.height)
            return;
        // Resizing in place keeps the old offset, which can leave Next off
        // screen. Remap the same view so the compositor can place it again.
        const native = viewLoader.Window.window;
        visible = false;
        native.width = implicitWidth;
        native.height = implicitHeight;
        visible = true;
    }
    function present(): void {
        WindowPresenter.present(window, windowAppId);
        view?.takeFocus();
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
    Loader {
        id: viewLoader
        anchors.fill: parent
        sourceComponent: window.whatsNew ? releaseView : welcomeView
        onLoaded: (item as Welcome).takeFocus()
    }
    Component {
        id: welcomeView
        Welcome {
            wallpaperTexture: wallpaper.texture
            dpr: window.devicePixelRatio
            error: window.error
            whatsNewLabel: window.whatsNewAvailable ? ReleaseContent.entryLabel() : ""
            onCloseRequested: window.dismissRequested()
            onShortcutsRequested: window.shortcutsRequested()
            onWhatsNewRequested: window.whatsNewRequested()
        }
    }
    Component {
        id: releaseView
        WhatsNew {
            wallpaperTexture: wallpaper.texture
            dpr: window.devicePixelRatio
            error: window.error
            onCloseRequested: window.dismissRequested()
            onLanguageRequested: window.languageRequested()
        }
    }
}
