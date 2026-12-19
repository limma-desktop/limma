// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell

Item {
    id: root
    readonly property bool translationsReady: Translation.initialize()
    width: 1240
    height: 810
    property string requestedPage: "displays"
    property bool navigationChecked: false
    function findItem(item, predicate) {
        if (predicate(item))
            return item;
        for (const child of item.children || []) {
            const found = findItem(child, predicate);
            if (found)
                return found;
        }
        return null;
    }
    readonly property var aboutPage: requestedPage === "about" ? findItem(view, item => item.details !== undefined && item.received !== undefined) : null
    readonly property var versionLabel: aboutPage ? findItem(aboutPage, item => item.objectName === "settings-about-version") : null
    readonly property var wordmark: aboutPage ? findItem(aboutPage, item => item.objectName === "settings-about-wordmark") : null
    readonly property bool privacyReady: requestedPage !== "privacy" || findItem(view, item => item.snapshot?.encryption?.state === "encrypted") !== null
    readonly property bool storageReady: requestedPage !== "storage" || findItem(view, item => item.inventory?.filesystems?.length === 1) !== null
    readonly property bool aboutReady: requestedPage !== "about" || (aboutPage !== null && aboutPage.received && aboutPage.details.computer === "LIMMA Test Computer")
    readonly property bool ready: navigationChecked && aboutReady && privacyReady && storageReady && wallpaper.status === Image.Ready && view.children.some(item => item.objectName === "settings-glass" && item.ready)
    readonly property var renderStats: ({
            requested_page: requestedPage,
            actual_page: view.page,
            about_details: aboutPage ? aboutPage.details : null,
            version_label: versionLabel ? versionLabel.text : "",
            wordmark_visible: !!wordmark && wordmark.visible && wordmark.width > 0 && wordmark.height > 0,
            available: view.availablePages.includes(requestedPage),
            keyboard_connected: niri.connected,
            graphics_api: GraphicsInfo.api
        })
    Image {
        id: wallpaper
        anchors.fill: parent
        source: Quickshell.env("LIMMA_FIXTURE_WALLPAPER")
        fillMode: Image.PreserveAspectCrop
    }
    QtObject {
        id: catalog
        readonly property bool writing: busy
        property bool busy: false
        property string state: "ready"
        property string lastStatus: ""
        property bool sessionApplied: true
        property var history: []
        // The wallpaper page reads the catalog's chooser; nothing here starts it.
        readonly property var wallpaperChooser: ({
                busy: false
            })
        property string wallpaperChooserError: ""
        function chooseWallpaper() {
        }
        property var wallpapers: [
            {
                name: "LIMMA landscape",
                path: Quickshell.env("LIMMA_FIXTURE_PICTURE")
            }
        ]
        function value(key) {
            return row(key).value;
        }
        function row(key) {
            const appearance = {
                "appearance.theme": "light",
                "appearance.style": "limma",
                "appearance.overview_still": "",
                "appearance.overview_video": "",
                "appearance.cursor": "automatic",
                "appearance.accent": "orange",
                "appearance.light_time": "07:00",
                "appearance.dark_time": "19:00"
            };
            if (Object.prototype.hasOwnProperty.call(appearance, key))
                return {
                    key: key,
                    value: appearance[key],
                    default: appearance[key],
                    editable: true
                };
            const value = key === "bar.autohide_mode" ? "fullscreen" : key === "appearance.gaps" ? 2 : key === "appearance.wallpaper" ? null : key === "windows.default_column_width" ? "full" : !["bar.autohide", "windows.focus_follows_mouse"].includes(key);
            return {
                key: key,
                value: value,
                default: value
            };
        }
    }
    SystemBackend {
        id: backend
        networkReady: true
        wifiEnabled: true
        wifiHardwareEnabled: true
        wifiDevices: [({
                    name: "Wireless adapter"
                })]
        networks: [({
                    key: "home-network",
                    name: "Home network",
                    signal: 0.82,
                    psk: true,
                    open: false,
                    device: "wireless0",
                    connected: true
                })]
    }
    SystemService {
        id: service
        backend: backend
        account: JSON.parse(Quickshell.env("LIMMA_FIXTURE_ACCOUNT"))
        live: false
        helpersEnabled: false
        brightness: ({
                state: "ready",
                percent: 75
            })
    }
    NiriService {
        id: niri
        binary: ""
    }
    DisplaysService {
        id: displays
    }
    SettingsPageRegistry {
        id: pageRegistry
    }
    SettingsView {
        id: view
        anchors.fill: parent
        catalog: catalog
        service: service
        niri: niri
        displays: displays
        availablePages: pageRegistry.availablePages
        wallpaperTexture: wallpaper.source
    }
    Component.onCompleted: Qt.callLater(() => {
        niri.model = {
            overview_open: false,
            keyboard_layouts: {
                names: ["English (US)", "Ukrainian"],
                current_idx: 0
            },
            windows: [],
            workspaces: [],
            outputs: []
        };
        niri.connection = "connected";
        const changed = view.navigate(requestedPage, "");
        if (changed !== view.availablePages.includes(requestedPage))
            throw new Error("Unavailable section navigation changed");
        navigationChecked = true;
    })
}
