// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
//! Expected locations and ownership; never stat, create or rewrite user files.
//!
//! Each path belongs to one of three zones: package, managed or yours.
use serde::Serialize;
use std::ffi::OsString;
use std::path::{Path, PathBuf};

#[derive(Debug, Serialize)]
pub struct Entry {
    pub id: &'static str,
    pub zone: &'static str,
    pub owner: &'static str,
    pub path: Option<PathBuf>,
    pub source: String,
    pub lifecycle: &'static str,
    pub change_via: &'static str,
    pub on_update: &'static str,
    pub history: &'static str,
}

#[derive(Debug, Serialize)]
pub struct Map {
    pub schema_version: u32,
    pub emaki_version: &'static str,
    pub entries: Vec<Entry>,
}

/// A zone with its attributes; one per kind of file on the zone page.
#[derive(Clone, Copy)]
struct Rules {
    zone: &'static str,
    change_via: &'static str,
    on_update: &'static str,
    history: &'static str,
}

/// Package files: an update replaces them whole, an edit is lost.
const PACKAGE: Rules = Rules {
    zone: "package",
    change_via: "not_by_hand",
    on_update: "replaced",
    history: "none",
};
/// Package files in /etc that pacman protects (backup=): an edit stays, the new file
/// is saved next to it as .pacnew.
const PACKAGE_ETC: Rules = Rules {
    zone: "package",
    change_via: "administrator",
    on_update: "replaced_unless_edited",
    history: "none",
};
/// Files maintained by installed `emaki settings` transactions.
const MANAGED: Rules = Rules {
    zone: "managed",
    change_via: "emaki_settings",
    on_update: "never_touched",
    history: "emaki_settings",
};
/// The core's own runtime directory: a lock, nothing to undo.
const MANAGED_RUNTIME: Rules = Rules {
    history: "none",
    ..MANAGED
};
/// Choices the shell stores on a click; outside the `emaki settings` history, no undo.
const SHELL_STATE: Rules = Rules {
    zone: "managed",
    change_via: "shell",
    on_update: "never_touched",
    history: "none",
};
/// The person's files in the home; no update writes them.
const YOURS: Rules = Rules {
    zone: "yours",
    change_via: "any",
    on_update: "never_written",
    history: "yours",
};
fn absolute(value: Option<OsString>) -> Option<PathBuf> {
    value.map(PathBuf::from).filter(|path| path.is_absolute())
}

fn xdg(key: &str, fallback: Option<&str>) -> (Option<PathBuf>, String) {
    if let Some(path) = absolute(std::env::var_os(key)) {
        return (Some(path), key.into());
    }
    let path = fallback
        .and_then(|suffix| absolute(std::env::var_os("HOME")).map(|home| home.join(suffix)));
    let source = match (&path, fallback) {
        (Some(_), Some(suffix)) => format!("HOME/{suffix}; {key} unset, empty or relative"),
        _ => format!("unresolved: {key} must be absolute; no implicit runtime directory"),
    };
    (path, source)
}

fn packaged(key: &str, value: Option<&str>, default: PathBuf) -> (Option<PathBuf>, String) {
    let path = value.map(PathBuf::from).unwrap_or(default);
    let source = format!("build:{key}; expected location, existence not probed");
    (path.is_absolute().then_some(path), source)
}

pub fn collect() -> Map {
    let prefix = option_env!("EMAKI_PREFIX").unwrap_or("/usr");
    let (data, data_source) = packaged(
        "EMAKI_DATADIR/EMAKI_PREFIX",
        option_env!("EMAKI_DATADIR"),
        Path::new(prefix).join("share/emaki"),
    );
    let (libexec, libexec_source) = packaged(
        "EMAKI_LIBEXECDIR/EMAKI_PREFIX",
        option_env!("EMAKI_LIBEXECDIR"),
        Path::new(prefix).join("libexec/emaki"),
    );
    let (sysconf, sysconf_source) = packaged(
        "EMAKI_SYSCONFDIR",
        option_env!("EMAKI_SYSCONFDIR"),
        PathBuf::from("/etc"),
    );
    let (config, config_source) = xdg("XDG_CONFIG_HOME", Some(".config"));
    let (state, state_source) = xdg("XDG_STATE_HOME", Some(".local/state"));
    let (runtime, runtime_source) = xdg("XDG_RUNTIME_DIR", None);
    let mut entries = Vec::new();
    let mut add =
        |id, owner, root: &Option<PathBuf>, suffix: &str, source: &str, lifecycle, rules: Rules| {
            entries.push(Entry {
                id,
                zone: rules.zone,
                owner,
                path: root.as_ref().map(|p| p.join(suffix)),
                source: source.into(),
                lifecycle,
                change_via: rules.change_via,
                on_update: rules.on_update,
                history: rules.history,
            });
        };
    add(
        "package_defaults",
        "emaki_package",
        &data,
        "",
        &data_source,
        "existing_layout",
        PACKAGE,
    );
    add(
        "niri_defaults",
        "emaki_package",
        &data,
        "niri/default.kdl",
        &data_source,
        "existing_layout",
        PACKAGE,
    );
    add(
        "system_xdg",
        "distribution_and_packages",
        &sysconf,
        "xdg",
        &sysconf_source,
        "existing_layout",
        PACKAGE_ETC,
    );
    add(
        "adapters",
        "distribution_adapter",
        &libexec,
        "adapters",
        &libexec_source,
        "planned",
        PACKAGE,
    );
    add(
        "personal_niri",
        "user",
        &config,
        "niri/config.kdl",
        &config_source,
        "existing_layout",
        YOURS,
    );
    add(
        "emaki_settings",
        "emaki_core_and_user",
        &config,
        "emaki/settings.toml",
        &config_source,
        "installed",
        MANAGED,
    );
    add(
        "legacy_managed_mimeapps",
        "emaki_generator",
        &config,
        "niri-mimeapps.list",
        &config_source,
        "installed",
        MANAGED,
    );
    add(
        "managed_mimeapps",
        "emaki_generator",
        &state,
        "emaki/defaults/mimeapps.list",
        &state_source,
        "installed",
        MANAGED,
    );
    add(
        "cases",
        "emaki_core_and_user",
        &config,
        "emaki/cases",
        &config_source,
        "planned",
        MANAGED,
    );
    add(
        "managed_generations",
        "emaki_generator",
        &state,
        "emaki/generations",
        &state_source,
        "installed",
        MANAGED,
    );
    add(
        "history",
        "emaki_core",
        &state,
        "emaki/history",
        &state_source,
        "installed",
        MANAGED,
    );
    add(
        "runtime",
        "emaki_core",
        &runtime,
        "emaki",
        &runtime_source,
        "planned",
        MANAGED_RUNTIME,
    );
    add(
        "lock_pam",
        "emaki_package",
        &sysconf,
        "pam.d/emaki-lock",
        &sysconf_source,
        "installed",
        PACKAGE_ETC,
    );
    for (id, suffix) in [
        ("shell_dock", "emaki/dock.json"),
        ("shell_apps", "emaki/apps.json"),
        ("shell_recent", "emaki/recent.json"),
        ("shell_notifications", "emaki/notifications.json"),
        ("shell_night_light", "emaki/night-light.json"),
        ("shell_welcome", "emaki/welcome.json"),
    ] {
        let lifecycle = "existing_layout";
        add(
            id,
            "emaki_shell",
            &state,
            suffix,
            &state_source,
            lifecycle,
            SHELL_STATE,
        );
    }
    for (id, suffix) in [
        ("personal_niri_emaki", "emaki/niri-emaki.kdl"),
        ("personal_kitty", "kitty/kitty.conf"),
        ("personal_qt6ct", "qt6ct/qt6ct.conf"),
        ("personal_wpaperd", "wpaperd/config.toml"),
    ] {
        let lifecycle = "existing_layout";
        add(
            id,
            "user",
            &config,
            suffix,
            &config_source,
            lifecycle,
            YOURS,
        );
    }
    Map {
        schema_version: crate::MAP_SCHEMA_VERSION,
        emaki_version: crate::VERSION,
        entries,
    }
}

impl Map {
    pub fn exit_code(&self) -> u8 {
        u8::from(self.entries.iter().any(|e| e.path.is_none()))
    }

    pub fn human(&self) -> String {
        let mut text = crate::i18n::format_text(
            "Emaki {emaki_version} — map format {schema_version} (expected paths, not an installed-file inventory)\n",
            &[
                ("emaki_version", (self.emaki_version).to_string()),
                ("schema_version", (self.schema_version).to_string()),
            ],
        );
        for entry in &self.entries {
            // Debug formatting escapes embedded newlines/control characters in paths.
            let path = entry
                .path
                .as_ref()
                .map(|p| format!("{p:?}"))
                .unwrap_or_else(|| crate::i18n::tr("unresolved"));
            let lifecycle = match entry.lifecycle {
                "isolated_profile_only" => {
                    crate::i18n::tr("isolated_profile_only, not connected yet")
                }
                other => other.into(),
            };
            text.push_str(&crate::i18n::format_text("{id}: {path}\n  zone: {zone}; on update: {on_update}; change via: {change_via}; history: {history}\n  owner: {owner}; {lifecycle}; source: {source}\n", &[
                ("id", (entry.id).to_string()),
                ("path", (path).to_string()),
                ("zone", (entry.zone).to_string()),
                ("on_update", (entry.on_update).to_string()),
                ("change_via", (entry.change_via).to_string()),
                ("history", (entry.history).to_string()),
                ("owner", (entry.owner).to_string()),
                ("lifecycle", (lifecycle).to_string()),
                ("source", (entry.source).to_string()),
            ]));
        }
        text
    }
}
