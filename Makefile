# SPDX-License-Identifier: GPL-3.0-or-later
.DEFAULT_GOAL := build

PREFIX  ?= /usr
DESTDIR ?=
DATADIR ?= $(PREFIX)/share/emaki
LIBEXECDIR ?= $(PREFIX)/libexec/emaki
LOCALSTATEDIR ?= /var/lib/emaki
EMAKI_PYTHON ?= $(PREFIX)/bin/python3

# Other packages' files and system defaults: where the host installs them, not under PREFIX.
EMAKI_XKB_RULES  ?= /usr/share/X11/xkb/rules/evdev.lst
EMAKI_PAM_KWALLET_INIT ?= /usr/lib/pam_kwallet_init
EMAKI_XDG_DATA_DIRS_DEFAULT ?= /usr/local/share:/usr/share
EMAKI_TRUSTED_PATH ?= /usr/bin
EMAKI_QS ?= /usr/bin/qs
EMAKI_QMLDIR ?= /usr/lib/qt6/qml
EMAKI_QT_PLUGINSDIR ?= /usr/lib/qt6/plugins

PATH_ARGS = --prefix "$(PREFIX)" --datadir "$(DATADIR)" --libexecdir "$(LIBEXECDIR)" \
	--xkb-rules "$(EMAKI_XKB_RULES)" --pam-kwallet-init "$(EMAKI_PAM_KWALLET_INIT)" \
	--xdg-data-dirs-default "$(EMAKI_XDG_DATA_DIRS_DEFAULT)" \
	--trusted-path "$(EMAKI_TRUSTED_PATH)" \
	--localstatedir "$(LOCALSTATEDIR)" --python "$(EMAKI_PYTHON)" --qs "$(EMAKI_QS)" \
	--qmldir "$(EMAKI_QMLDIR)" --qt-pluginsdir "$(EMAKI_QT_PLUGINSDIR)"

BIN     = $(DESTDIR)$(PREFIX)/bin
SHARE   = $(DESTDIR)$(DATADIR)
ICONS   = $(DESTDIR)$(PREFIX)/share/icons
CURSOR_THEMES = Emaki-White Emaki-Dark
SYSTEMD = $(DESTDIR)$(PREFIX)/lib/systemd
QSB      ?= $(or $(shell command -v qsb),/usr/lib/qt6/bin/qsb)
CORE_BIN  = $(CARGO_TARGET_DIR)/release/emaki
CAPTURE_BUILD ?= $(CURDIR)/.cache/capture-build
CAPTURE_BIN = $(CAPTURE_BUILD)/emaki-capture-recorder
SUDO_BUILD = $(CURDIR)/.cache/sudo-build
SUDO_SRC = $(wildcard sudo/*.cpp sudo/*.hpp sudo/*.in) sudo/CMakeLists.txt sudo/qmldir sudo/plugins.qmltypes
SUDO_ARTIFACTS = $(SUDO_BUILD)/pam_emaki_sudo.so $(SUDO_BUILD)/emaki-sudo-broker $(SUDO_BUILD)/emaki-sudo $(SUDO_BUILD)/qml/Emaki/Sudo/libemakisudoplugin.so $(SUDO_BUILD)/emaki-sudo-pam $(SUDO_BUILD)/emaki-sudo.service $(SUDO_BUILD)/emaki-sudo-cleanup.service

.PHONY: paths
paths:
	python3 scripts/render-paths $(PATH_ARGS) --source "$(CURDIR)"

# The emaki CLI binary (crates/), built reproducibly by scripts/core-package.py.
CARGO_HOME      ?= $(HOME)/.cargo
CARGO_TARGET_DIR ?= $(CURDIR)/target
EMAKI_PREFIX     ?= $(PREFIX)
EMAKI_DATADIR    ?= $(DATADIR)
EMAKI_LIBEXECDIR ?= $(LIBEXECDIR)
EMAKI_SYSCONFDIR ?= /etc
EMAKI_BUSCTL     ?= busctl
EMAKI_PW_CLI     ?= pw-cli
EMAKI_NIRI       ?= niri

CORE_ENV = CARGO_HOME="$(CARGO_HOME)" CARGO_TARGET_DIR="$(CARGO_TARGET_DIR)" \
	EMAKI_PREFIX="$(EMAKI_PREFIX)" EMAKI_DATADIR="$(EMAKI_DATADIR)" \
	EMAKI_LIBEXECDIR="$(EMAKI_LIBEXECDIR)" EMAKI_SYSCONFDIR="$(EMAKI_SYSCONFDIR)" \
	EMAKI_BUSCTL="$(EMAKI_BUSCTL)" EMAKI_PW_CLI="$(EMAKI_PW_CLI)" EMAKI_NIRI="$(EMAKI_NIRI)" EMAKI_XKB_RULES="$(EMAKI_XKB_RULES)"

.PHONY: prepare-core build-core check-core

# Fetch only in the preparation phase; compilation and installation stay offline.
# Use the same cache for standalone checks and makepkg's prepare/build functions.
prepare-core:
	env $(CORE_ENV) cargo fetch --locked --target "$$(rustc --print host-tuple)"

# No live desktop or external services; socket peers and system helpers are fixtures.
check-core: paths
	env $(CORE_ENV) cargo test --locked -p emaki-cli -p emaki-core
	env $(CORE_ENV) cargo test --locked -p emaki-cli --features test-hooks --test settings

build-core:
	env $(CORE_ENV) python scripts/core-package.py build

CORE_SRC   = Cargo.toml Cargo.lock $(wildcard crates/*/Cargo.toml) \
	$(shell find crates -path '*/src/*' -type f) \
	tokens.toml themes/catalog.json niri/default.kdl niri/theme.kdl niri/shell.kdl \
	hypr/hyprlock.conf qt6ct/emaki.conf packaging/emaki-config/kdeglobals
SHADER_SRC = $(wildcard shell/shaders/*.frag)
SHADERS    = $(patsubst shell/shaders/%,.cache/shell-shaders/%.qsb,$(SHADER_SRC))
NOT_ROOT   = if [ "$$(id -u)" = 0 ]; then \
	echo "make: $@ is missing or older than its sources. Build as your regular user:" >&2; \
	echo "    make build" >&2; exit 1; fi

.PHONY: build shell-shaders
build: paths $(CORE_BIN) $(SHADERS) build-sudo build-capture build-i18n

# Qt and gettext share the locale selection and catalogue directory. The plugin
# adds QTranslator support to plain QQmlEngine without modifying Quickshell.
I18N_BUILD = $(CURDIR)/.cache/i18n-native
.PHONY: build-i18n check-i18n-build install-i18n translations-update
build-i18n:
	@$(NOT_ROOT)
	cmake -S i18n/native -B "$(I18N_BUILD)" -DCMAKE_BUILD_TYPE=Release \
		-DCMAKE_INSTALL_PREFIX="$(PREFIX)" -DEMAKI_LOCALE_DIR="$(DATADIR)/locale"
	cmake --build "$(I18N_BUILD)" --parallel 2
	python3 i18n/catalogues.py compile

I18N_ARTIFACTS = $(I18N_BUILD)/qml/Emaki/I18n/libemakii18nplugin.so $(I18N_BUILD)/qml/Emaki/I18n/qmldir
$(I18N_ARTIFACTS) &: $(wildcard i18n/native/*)
	$(NOT_ROOT)
	$(MAKE) build-i18n

check-i18n-build: $(I18N_ARTIFACTS)
	@if [ "$$(cat $(I18N_BUILD)/install-paths 2>/dev/null)" != '$(PREFIX)|$(DATADIR)/locale' ]; then \
		$(NOT_ROOT); $(MAKE) build-i18n; fi
	@if [ "$$(id -u)" != 0 ]; then python3 i18n/catalogues.py compile; \
	else python3 i18n/install.py --check-built; fi

translations-update:
	python3 i18n/catalogues.py update

install-i18n: check-i18n-build
	install -Dm644 $(I18N_BUILD)/qml/Emaki/I18n/libemakii18nplugin.so $(DESTDIR)$(EMAKI_QMLDIR)/Emaki/I18n/libemakii18nplugin.so
	install -Dm644 i18n/native/qmldir $(DESTDIR)$(EMAKI_QMLDIR)/Emaki/I18n/qmldir
	install -Dm644 scripts/emaki_i18n.py $(DESTDIR)$(LIBEXECDIR)/emaki_i18n.py
	install -Dm644 scripts/emaki_i18n.py $(SHARE)/shell/helpers/emaki_i18n.py
	python3 i18n/install.py --destination "$(SHARE)/locale"

$(CORE_BIN): $(CORE_SRC)
	@$(NOT_ROOT)
	$(MAKE) build-core
	touch $@

$(SHADERS) &: $(SHADER_SRC)
	@$(NOT_ROOT)
	@[ -x "$(QSB)" ] || { echo "make: qsb is missing ($(QSB)); install qt6-shadertools (packaging/emaki-config)." >&2; exit 1; }
	QSB="$(QSB)" python scripts/build-shell-shaders

shell-shaders:
	python scripts/build-shell-shaders

# Emoji names for the launcher from Unicode CLDR; checked in, so packages need no Unicode data.
.PHONY: emoji-data
emoji-data:
	python scripts/build-emoji-data --font "$$(fc-match -f '%{file}' 'Noto Color Emoji')"

.PHONY: install-cursors
install-cursors:
	set -e; for theme in $(CURSOR_THEMES); do \
		install -Dm644 "cursors/$$theme/index.theme" "$(ICONS)/$$theme/index.theme"; \
		install -dm755 "$(ICONS)/$$theme/cursors"; \
		cp -P --no-preserve=ownership "cursors/$$theme/cursors/"* "$(ICONS)/$$theme/cursors/"; \
	done

.PHONY: uninstall-cursors
uninstall-cursors:
	set -e; for theme in $(CURSOR_THEMES); do \
		for file in cursors/$$theme/cursors/*; do \
			rm -f "$(ICONS)/$$theme/cursors/$${file##*/}"; \
		done; \
		rm -f "$(ICONS)/$$theme/index.theme"; \
		rmdir --ignore-fail-on-non-empty "$(ICONS)/$$theme/cursors" "$(ICONS)/$$theme"; \
	done

.PHONY: cursors
cursors:
	python3 scripts/build-cursors

# The recorder uses runtime GStreamer plugins; no recorder SDK is needed to build.
.PHONY: build-capture
build-capture: $(CAPTURE_BIN) $(CAPTURE_BUILD)/dmabuf.py

$(CAPTURE_BIN): capture/recorder.py
	@$(NOT_ROOT)
	install -Dm755 $< "$@"

$(CAPTURE_BUILD)/dmabuf.py: capture/dmabuf.py
	@$(NOT_ROOT)
	install -Dm644 $< "$@"

.PHONY: build-sudo check-sudo-build
build-sudo:
	@$(NOT_ROOT)
	cmake -S sudo -B "$(SUDO_BUILD)" -DCMAKE_BUILD_TYPE=RelWithDebInfo \
		-DCMAKE_INSTALL_PREFIX="$(PREFIX)" -DEMAKI_DATADIR="$(DATADIR)" -DEMAKI_LIBEXECDIR="$(LIBEXECDIR)" \
		-DEMAKI_PAM_MODULE="$(PREFIX)/lib/security/pam_emaki_sudo.so"
	cmake --build "$(SUDO_BUILD)" --parallel 2
	touch $(SUDO_ARTIFACTS)

$(SUDO_ARTIFACTS) &: $(SUDO_SRC)
	@$(NOT_ROOT)
	$(MAKE) build-sudo

check-sudo-build: $(SUDO_ARTIFACTS)
	@if [ "$$(cat $(SUDO_BUILD)/install-paths 2>/dev/null)" != '$(PREFIX)|$(DATADIR)|$(LIBEXECDIR)' ]; then \
		$(NOT_ROOT); $(MAKE) build-sudo; fi

