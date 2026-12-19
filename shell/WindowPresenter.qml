// SPDX-License-Identifier: GPL-3.0-or-later
pragma Singleton
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io

Scope {
    id: presenter
    property string targetAppId: ""
    function focusTarget(windows: var, appId: string): var {
        // Several windows can belong to the same shell process.
        return windows?.find(w => w.pid === Quickshell.processId && w.app_id === appId);
    }
    function present(window: FloatingWindow, appId: string): void {
        targetAppId = appId;
        if (!window.backingWindowVisible) {
            window.visible = false;
            window.visible = true;
        }
        window.minimized = false;
        const native = window.contentItem.Window.window;
        if (native?.active)
            return;
        native?.requestActivate();
        // An IPC request can arrive from another workspace without an
        // activation token. Focus the existing surface to preserve its layout.
        if (socket.path && !deadline.running) {
            deadline.restart();
            socket.connected = true;
        }
    }
    function finish(): void {
        deadline.stop();
        socket.connected = false;
    }
    Timer {
        id: deadline
        interval: 1000
        onTriggered: presenter.finish()
    }
    Socket {
        id: socket
        path: Quickshell.env("NIRI_SOCKET")
        onError: presenter.finish()
        onConnectionStateChanged: {
            if (connected) {
                write('"Windows"\n');
                flush();
            } else {
                deadline.stop();
            }
        }
        parser: SplitParser {
            onRead: line => {
                let item = null;
                try {
                    const windows = JSON.parse(line).Ok?.Windows;
                    item = presenter.focusTarget(windows, presenter.targetAppId);
                } catch (_) {}
                if (!item || item.is_focused || !Number.isSafeInteger(item.id)) {
                    presenter.finish();
                    return;
                }
                socket.write(JSON.stringify({
                    Action: {
                        FocusWindow: {
                            id: item.id
                        }
                    }
                }) + "\n");
                socket.flush();
            }
        }
    }
}
