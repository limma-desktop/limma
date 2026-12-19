// Copyright (C) 2026 Artur Yakymenko
// SPDX-License-Identifier: GPL-3.0-or-later
//! Portable LIMMA core, independent of the graphical shell and package manager.
//!
//! Discovery, explicit niri actions, and isolated-profile managed settings.

pub mod i18n;
pub mod map;
pub mod niri;
pub mod settings;
pub mod state;
mod transport;

/// The desktop build can be identified independently of the Rust crate version.
pub const VERSION: &str = match option_env!("LIMMA_VERSION") {
    Some(version) if !version.is_empty() => version,
    _ => "local",
};

/// Independently versioned public JSON contracts (additive fields are allowed).
pub const STATE_SCHEMA_VERSION: u32 = 1;
pub const MAP_SCHEMA_VERSION: u32 = 1;
