// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
import QtQuick
import QtTest
import Quickshell
ShellRoot {
    Window {
        id: window
        width: 960; height: 700; visible: true
        color: ShellPalette.managerBackground
        Rectangle { anchors.fill: parent; color: ShellPalette.managerBackground }
        NotesView { id: view; anchors.fill: parent }
        TextEdit { id: pasteSource; visible: false; textFormat: TextEdit.PlainText }
        NotesIsland { id: island; x: 570; y: 10; width: implicitWidth; height: implicitHeight }
        TestCase {
            name: "Notes"
            when: window.visible
            function test_notes() {
                SettingsBridge.values = [{key: "appearance.theme", value: Quickshell.env("NOTES_TEST_THEME") || "light"}];
                tryCompare(NotesService, "ready", true, 5000);
                compare(island.visible, false);
                // A partial snapshot can arrive before the first note is opened.
                window.width = 320;
                window.height = 400;
                const warnings = Array.from({length: 20}, (_, i) => "Unreadable file " + i);
                NotesService.accept(JSON.stringify({type: "snapshot", notes: [], errors: warnings}));
                const notice = findChild(view, "notesListNotice");
                const empty = findChild(view, "notesEmpty");
                tryVerify(() => notice && notice.visible && notice.height > 0, 1000);
                compare(notice.text, warnings.join("\n"));
                verify(notice.contentHeight > notice.height);
                mouseWheel(notice, notice.width / 2, notice.height / 2, 0, -120);
                tryVerify(() => notice.contentItem.contentY > 0, 1000);
                verify(!empty.visible);
                const noteList = findChild(view, "notesList");
                verify(noteList.height >= 80);
                window.height = 288;
                tryCompare(view, "height", 288);
                tryVerify(() => notice.visible && notice.height > 0 && noteList.height >= 80 && noteList.mapToItem(view, 0, 0).y + noteList.height <= view.height, 1000);
                verify(notice.contentHeight > notice.height);
                window.width = 960;
                const editorNotice = findChild(view, "notesEditorNotice");
                tryVerify(() => editorNotice.visible && !notice.visible, 1000);
                verify(editorNotice.contentHeight > editorNotice.height);
                const start = findChild(view, "notesStart");
                verify(!start.visible);
                NotesService.accept(JSON.stringify({type: "snapshot", notes: [], errors: []}));
                compare(NotesService.error, "");
                verify(!editorNotice.visible && empty.visible && start.visible);
                window.height = 700;
                view.create();
                tryVerify(() => !!view.selectedId, 5000);
                const id = view.selectedId;
                const title = findChild(view, "notesTitle");
                verify(title && title.activeFocus && title.text.length > 0);
                compare(title.selectedText, title.text);
                for (const key of "weekend")
                    keyClick(key);
                compare(title.text, "weekend");
                compare(view.draft, "weekend\n");
                // Pasting a list over the selected title keeps its lines and moves the caret into the body.
                const editor = findChild(view, "notesBody");
                function paste(text) {
                    pasteSource.text = text;
                    pasteSource.selectAll();
                    pasteSource.copy();
                    keyClick(Qt.Key_V, Qt.ControlModifier);
                }
                title.selectAll();
                const list = "Checklist\n- [ ] First\n- [x] Second\n\nEnd";
                paste(list);
                compare(view.draft, list);
                compare(title.text, "Checklist");
                verify(editor.activeFocus);
                compare(editor.cursorPosition, editor.length);
                tryVerify(() => !view.dirty && !view.pendingId, 5000);
                compare(NotesService.find(id).body, list);
                title.forceActiveFocus();
                title.cursorPosition = 5;
                paste(" one\nNew ");
                compare(view.draft, "Check one\nNew list\n- [ ] First\n- [x] Second\n\nEnd");
                compare(editor.cursorPosition, 4);
                keyClick("!");
                compare(editor.text.split("\n")[0], "New !list");
                title.forceActiveFocus();
                view.draft = "Weekend\n- [ ] Read a book\n- [x] Walk outside";
                view.save(false);
                tryCompare(view, "pendingId", "", 5000);
                compare(NotesService.find(id).body, view.draft);
                view.editing = true;
                view.draft += "\nSubmitted text";
                const submitted = view.draft;
                view.save(false);
                verify(!!view.pendingId);
                view.draft += "\nTyped while saving";
                tryCompare(view, "pendingId", "", 5000);
                compare(view.savedBody, submitted);
                verify(view.draft.endsWith("Typed while saving"));
                verify(view.dirty);
                verify(view.editing);
                view.save(false);
                tryCompare(view, "pendingId", "", 5000);
                verify(!view.dirty);
                verify(view.editing);
                view.send("notes.pin", {noteId: id, revision: view.revision, pinned: true});
                tryCompare(view, "pendingId", "", 5000);
                compare(island.visible, true);
                compare(island.width, 40);
                island.expanded = true;
                tryCompare(island, "expansion", 1, 1000);
                compare(island.width, 360);
                view.draft += "\nLocal draft";
                NotesService.request("notes.addTask", {noteId: id, revision: view.revision, text: "Elsewhere"});
                tryCompare(view, "conflict", true, 5000);
                verify(view.draft.endsWith("Local draft"));
                wait(750);
                verify(view.conflict);
                verify(!NotesService.find(id).body.includes("Local draft"));
                view.save(true);
                tryCompare(view, "pendingId", "", 5000);
                verify(view.selectedId !== id);
                verify(NotesService.find(view.selectedId).body.endsWith("Local draft"));
                compare(title.selectedText, "");
                compare(NotesService.notes.length, 2);
                island.taskDrafts = ({[id]: "Submitted task"});
                island.addTask(NotesService.find(id), "Submitted task");
                island.taskDrafts = ({[id]: "Next task"});
                tryVerify(() => !Object.keys(island.pendingAdds).length, 5000);
                compare(island.taskDrafts[id], "Next task");
                // Enter adds the task; the snapshot and result keep the field focused and empty it.
                island.taskDrafts = ({});
                const row = findChild(island, "pinnedNote:" + id);
                verify(row !== null);
                const task = findChild(row, "pinnedTask");
                task.forceActiveFocus();
                for (const key of "Buy milk")
                    keyClick(key);
                compare(task.text, "Buy milk");
                keyClick(Qt.Key_Return);
                tryVerify(() => NotesService.find(id).body.includes("- [ ] Buy milk"), 5000);
                tryCompare(task, "text", "", 5000);
                verify(findChild(island, "pinnedNote:" + id) === row);
                verify(task.activeFocus, "the add-task field keeps focus after Enter");
                island.unpin(NotesService.find(id));
                tryCompare(island, "visible", false, 5000);
                view.draft += "\nSaved as I type";
                tryVerify(() => !view.dirty && !view.pendingId, 5000);
                verify(NotesService.find(view.selectedId).body.endsWith("Saved as I type"));
                const previous = view.selectedId;
                view.compact = true;
                view.select("");
                view.quickText = "A quick thought";
                if (Quickshell.env("NOTES_TEST_SHOT")) {
                    window.width = 560;
                    wait(50);
                    let compactSaved = false;
                    verify(window.contentItem.grabToImage(result => compactSaved = result.saveToFile(Quickshell.env("NOTES_TEST_SHOT").replace(".png", "-compact.png"))));
                    tryVerify(() => compactSaved, 5000);
                    window.width = 960;
                }
                view.quickCreate();
                tryVerify(() => !!view.selectedId && view.selectedId !== previous && !view.pendingId, 5000);
                compare(NotesService.find(view.selectedId).body, "A quick thought");
                compare(view.quickText, "");
                compare(title.selectedText, "");
                compare(title.cursorPosition, title.length);
                view.compact = false;
                view.select(previous);
                wait(100);
                if (Quickshell.env("NOTES_TEST_SHOT")) {
                    let saved = false;
                    verify(window.contentItem.grabToImage(result => saved = result.saveToFile(Quickshell.env("NOTES_TEST_SHOT"))));
                    tryVerify(() => saved, 5000);
                }
                // The in-place editor and rendered tasks share one scroll surface.
                view.draft = "Long note\n" + Array.from({length: 80}, (_, i) => "- [ ] Line " + i).join("\n");
                const writer = findChild(view, "notesEditScroll");
                tryVerify(() => writer.visible && writer.contentHeight > writer.height + 100, 2000, "the editor scrolls a long note");
                tryVerify(() => !view.dirty && !view.pendingId, 5000);
                // Keep the position when revisiting the same note. Open a different one at its title.
                view.create("Another note\n" + "Text\n".repeat(80));
                tryVerify(() => !!view.selectedId && view.selectedId !== previous && !view.pendingId, 5000);
                const body = findChild(view, "notesBody");
                body.forceActiveFocus();
                keyClick(Qt.Key_End, Qt.ControlModifier);
                tryVerify(() => writer.contentItem.contentY > 200, 1500);
                view.select(view.selectedId);
                verify(writer.contentItem.contentY > 200);
                view.select(previous);
                tryCompare(title, "text", "Long note", 1500);
                wait(80);
                verify(title.mapToItem(writer, 0, 0).y >= 0, "switching notes must reveal the title");
                verify(!view.dirty);
                // Narrow columns keep a full-width list and a reachable editor/back action.
                window.width = 390;
                view.select("");
                tryVerify(() => !view.split && findChild(view, "notesList").visible, 2000);
                view.select(previous);
                tryVerify(() => writer.visible && !findChild(view, "notesList").visible, 2000);
                const back = findChild(view, "notesBack");
                verify(back.visible);
                mouseClick(back);
                tryVerify(() => findChild(view, "notesList").visible, 2000);
                view.select(previous);
                window.width = 320;
                wait(50);
                verify(body.width > 240 && body.width <= window.width);
                body.forceActiveFocus();
                body.cursorPosition = body.length;
                keyClick(Qt.Key_End, Qt.ControlModifier);
                keyClick("!");
                tryVerify(() => NotesService.find(previous).body.endsWith("!"), 5000);
                // The title can wrap beyond a whole page. Moving between fields can
                // change the focused caret without changing its rectangle.
                function caretInView(field) {
                    const rect = field.cursorRectangle;
                    const y = field.mapToItem(writer, rect.x, rect.y).y;
                    return field.activeFocus && y >= -1 && y + rect.height <= writer.height + 1;
                }
                window.height = 288;
                view.draft = "Long title ".repeat(48) + "\nBody";
                title.forceActiveFocus();
                keyClick(Qt.Key_End, Qt.ControlModifier);
                tryVerify(() => title.height > writer.height && caretInView(title), 1500);
                keyClick(Qt.Key_Home, Qt.ControlModifier);
                tryVerify(() => caretInView(title), 1500);
                keyClick(Qt.Key_Return);
                tryVerify(() => caretInView(body), 1500);
                window.width = 800;
                tryVerify(() => view.split && caretInView(body), 1500);
                window.width = 320;
                tryVerify(() => !view.split && caretInView(body), 1500);
                // Task actions keep their source-line identity after the title/body split.
                view.draft = "Tasks\nA short introduction\n- [ ] One task";
                tryVerify(() => !view.dirty && !view.pendingId, 5000);
                findChild(view, "notesChecklist").toggled(2);
                tryVerify(() => NotesService.find(previous).body.includes("- [x] One task"), 5000);
                // Moving the file elsewhere must not leave an empty editor marked as saved.
                tryVerify(() => !view.dirty && !view.pendingId, 5000);
                NotesService.request("notes.delete", {noteId: previous, revision: view.revision});
                tryVerify(() => !NotesService.find(previous), 5000);
                compare(view.selectedId, "");
                verify(view.showList && !writer.visible && !!view.notice);
                view.select(previous);
                compare(view.selectedId, "");
                verify(!!view.notice);
                view.select(id);
                verify(!view.notice && writer.visible);
                view.draft += "\nLocal changes";
                const unsaved = view.draft;
                NotesService.request("notes.delete", {noteId: id, revision: view.revision});
                tryVerify(() => view.conflict && !NotesService.find(id), 5000);
                compare(view.draft, unsaved);
                compare(view.selectedId, id);
                view.reload();
                compare(view.selectedId, "");
                verify(view.showList && !writer.visible);
                console.log("NOTES_TEST_PASS");
            }
            onCompletedChanged: if (completed) console.log("NOTES_RESULT", qtest_results.passCount, qtest_results.failCount)
        }
    }
}
