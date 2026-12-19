// SPDX-License-Identifier: GPL-3.0-or-later
pragma ComponentBehavior: Bound
import QtQuick
import QtTest
import Quickshell

ShellRoot {
    NiriService {
        id: niri
        binary: ""
    }
    ShellOutputs {
        id: outputs
        niri: niri
        headless: true
        enabled: false
        screens: []
    }
    PolkitPromptService {
        id: service
        outputs: outputs
    }
    TestCase {
        name: "ProductionPolkitLoad"
        when: true
        function test_productionTypes(): void {
            tryVerify(() => !!service.surfaceObject && !!service.sudoService);
            const surface = service.surfaceObject as PolkitPromptSurface;
            verify(surface !== null);
            verify((surface.controller.backend.polkitBackend as PolkitAdapter) !== null);
            const prompt = service.sudoService;
            compare(prompt.outputs, outputs);
            compare(prompt.locked, true);
            compare(prompt.active, false);
            prompt.prepareLock();
            compare(prompt.active, false);
            console.info("POLKIT_SERVICE_OK");
        }
    }
}
