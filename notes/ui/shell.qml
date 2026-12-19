// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
//@ pragma UseQApplication
//@ pragma AppId limma-notes
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "file:@LIMMA_DATADIR@/shell" as Shell

ShellRoot {
    id: root
    readonly property bool translationsReady: Shell.Translation.initialize()
    property string pendingNote: Quickshell.env("LIMMA_NOTES_ID") || ""
    Component.onCompleted: Quickshell.watchFiles = false
    Shell.SettingsCatalog { active: false; helper: Shell.Platform.dataDir + "/shell/helpers/launcher-tools.py" }
    FloatingWindow {
        id: window
        title: view.dirty ? qsTranslate("shell", "LIMMA Notes — Unsaved draft") : qsTranslate("shell", "LIMMA Notes")
        implicitWidth: 1040
        implicitHeight: 740
        minimumSize: Qt.size(320, 288)
        Shell.WindowFit { target: window; appId: "limma-notes" }
        color: Shell.ShellPalette.managerBackground
        // Closing retains the window and draft until this process is opened again.
        onClosed: visible = false
        Shell.NotesView { id: view; anchors.fill: parent }
    }
    Connections {
        target: Shell.NotesService
        function onReadyChanged(): void {
            if (Shell.NotesService.ready && root.pendingNote) {
                view.select(root.pendingNote);
                root.pendingNote = "";
            }
        }
    }
    IpcHandler {
        target: "notes"
        function present(noteId: string): string {
            Shell.WindowPresenter.present(window, "limma-notes");
            if (noteId) {
                if (Shell.NotesService.ready)
                    view.select(noteId);
                else
                    root.pendingNote = noteId;
            }
            return "presented";
        }
    }
}
