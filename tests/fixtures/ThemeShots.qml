// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell

// Draw each test surface over the same background as the desktop.
Item {
    id: root
    width: 1536
    height: 960
    required property string shot
    required property string theme
    required property string accent
    required property string wallpaper
    readonly property bool notice: shot === "notification" || shot === "reminder"
    readonly property bool ready: surface.status === Loader.Ready && surface.item.ready
    readonly property var renderStats: ({
            dark: ShellPalette.dark,
            graphics_api: GraphicsInfo.api,
            nativeText: Quickshell.env("QML_DISABLE_DISTANCEFIELD") === "1",
            notificationVisible: notice && surface.item?.fixtureScene.peekIds.length === 1
        })
    function setPalette(): void {
        const rows = [
            {
                key: "appearance.theme",
                value: root.theme
            },
            {
                key: "appearance.accent",
                value: root.accent
            }
        ];
        if (JSON.stringify(rows) !== JSON.stringify(SettingsBridge.values))
            SettingsBridge.values = rows;
    }
    Component.onCompleted: setPalette()
    Connections {
        target: SettingsBridge
        function onValuesChanged(): void {
            Qt.callLater(root.setPalette);
        }
    }
    Image {
        anchors.fill: parent
        source: root.wallpaper
        fillMode: Image.PreserveAspectCrop
    }
    Loader {
        id: surface
        anchors.fill: parent
        sourceComponent: root.shot === "lock" ? locked : ["osd", "privacy"].includes(root.shot) ? popup : desktop
    }
    Component {
        id: desktop
        ShellRender {
            id: instance
            shot: root.notice ? "bar" : root.shot
            wallpaper: root.wallpaper
            textureScale: 1
            Timer {
                interval: 350
                running: true
                onTriggered: {
                    const scene = instance.fixtureScene;
                    scene.dockStore.pinned = ["fixture-browser", "limma-store", "fixture-files"];
                    if (!root.notice)
                        return;
                    const update = root.shot === "reminder";
                    scene.notifications.entries = [
                        {
                            id: 901,
                            app: update ? "LIMMA Store" : "Calendar",
                            icon: update ? "limma-store" : "",
                            summary: update ? "Restart to finish the update" : "Design review",
                            body: update ? "Save your work before restarting." : "Your meeting starts in ten minutes.",
                            time: Date.now(),
                            object: null,
                            deadline: 0,
                            actions: []
                        }
                    ];
                    scene.peekIds = [901];
                    scene.clockPresent = true;
                    scene.clockExpansion = 1;
                }
            }
        }
    }
    Component {
        id: locked
        LockSurface {
            id: lock
            readonly property bool ready: glassReady
            auth: AuthController {}
            environment: LockEnvironment {
                layout: "English"
            }
            session: LockSession {
                auth: lock.auth
                started: false
                active: false
                secure: true
                phase: "locked"
                clock: 10
                elapsed: 10
                reducedMotion: true
            }
        }
    }
    Component {
        id: popup
        Item {
            readonly property bool ready: backdrop.ready
            DockBackdrop {
                id: backdrop
                mode: "wallpaper"
                wallpaperTexture: root.wallpaper
                screenWidth: root.width
                screenHeight: root.height
                dpr: 1
            }
            Osd {
                x: root.width - 290
                y: 100
                backdrop: backdrop
                kind: "sound"
                value: 64
                label: "Speakers"
                shown: root.shot === "osd"
                deadline: Date.now() + 600000
            }
            PrivacyPanel {
                backdrop: backdrop
                opened: root.shot === "privacy"
                expansion: opened ? 1 : 0
                viewportWidth: root.width
                viewportHeight: root.height
                kinds: ["mic"]
                rows: [
                    {
                        what: "mic",
                        label: "Recorder",
                        note: "Microphone",
                        tag: "Audio"
                    }
                ]
            }
        }
    }
}
