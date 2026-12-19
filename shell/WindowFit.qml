// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io

Scope {
    id: fit
    required property FloatingWindow target
    required property string appId
    // Floating windows keep their initial size when an output shrinks.
    // A manual resize on the same output must remain under the user's control.
    property size area: Qt.size(target.contentItem.Screen.width, target.contentItem.Screen.height)
    property size previous: Qt.size(0, 0)
    property bool pending: false
    readonly property bool active: target.backingWindowVisible && target.contentItem.Window.active && !target.minimized && !target.maximized && !target.fullscreen
    onAreaChanged: {
        pending = target.backingWindowVisible && (area.width < previous.width || area.height < previous.height);
        previous = area;
        if (pending)
            Qt.callLater(check);
    }
    onActiveChanged: if (pending && active)
        Qt.callLater(check)
    function oversized(): bool {
        return active && area.width > 0 && area.height > 0 && (target.width > area.width || target.height > area.height);
    }
    function check(): void {
        if (!pending || !active || deadline.running)
            return;
        pending = false;
        if (!socket.path || !oversized())
            return;
        deadline.restart();
        socket.connected = true;
    }
    function finish(): void {
        deadline.stop();
        socket.connected = false;
    }
    Timer {
        id: deadline
        interval: 1000
        onTriggered: fit.finish()
    }
    Socket {
        id: socket
        path: Quickshell.env("NIRI_SOCKET")
        onError: fit.finish()
        onConnectionStateChanged: {
            if (connected) {
                write('"Windows"\n');
                flush();
            }
        }
        parser: SplitParser {
            onRead: line => {
                let item = null;
                try {
                    item = WindowPresenter.focusTarget(JSON.parse(line).Ok?.Windows, fit.appId);
                } catch (_) {}
                if (!item?.is_floating || !item.is_focused || !Number.isSafeInteger(item.id) || !fit.oversized()) {
                    fit.finish();
                    return;
                }
                // Keep the existing surface and draft. A smaller window can
                // still extend past the edge at its old floating position.
                const native = fit.target.contentItem.Window.window;
                const minimum = fit.target.minimumSize;
                native.width = Math.min(native.width, Math.max(minimum.width, fit.area.width - 48));
                native.height = Math.min(native.height, Math.max(minimum.height, fit.area.height - 120));
                socket.write(JSON.stringify({
                    Action: {
                        CenterWindow: {
                            id: item.id
                        }
                    }
                }) + "\n");
                socket.flush();
            }
        }
    }
}
