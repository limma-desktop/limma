# SPDX-License-Identifier: GPL-3.0-or-later
.DEFAULT_GOAL := build

PREFIX  ?= /usr
DESTDIR ?=
DATADIR ?= $(PREFIX)/share/limma
LIBEXECDIR ?= $(PREFIX)/libexec/limma
LOCALSTATEDIR ?= /var/lib/limma

# Other packages' files and system defaults: where the host installs them, not under PREFIX.
LIMMA_PYTHON ?= /usr/bin/python3
LIMMA_XKB_RULES  ?= /usr/share/X11/xkb/rules/evdev.lst
LIMMA_PAM_KWALLET_INIT ?= /usr/lib/pam_kwallet_init
LIMMA_XDG_DATA_DIRS_DEFAULT ?= /usr/local/share:/usr/share
LIMMA_TRUSTED_PATH ?= /usr/bin
LIMMA_QS ?= /usr/lib/limma/qs
LIMMA_QMLDIR ?= /usr/lib/qt6/qml
LIMMA_QT_PLUGINSDIR ?= /usr/lib/qt6/plugins

PATH_ARGS = --prefix "$(PREFIX)" --datadir "$(DATADIR)" --libexecdir "$(LIBEXECDIR)" \
	--xkb-rules "$(LIMMA_XKB_RULES)" --pam-kwallet-init "$(LIMMA_PAM_KWALLET_INIT)" \
	--xdg-data-dirs-default "$(LIMMA_XDG_DATA_DIRS_DEFAULT)" \
	--trusted-path "$(LIMMA_TRUSTED_PATH)" \
	--localstatedir "$(LOCALSTATEDIR)" --python "$(LIMMA_PYTHON)" --qs "$(LIMMA_QS)" \
	--qmldir "$(LIMMA_QMLDIR)" --qt-pluginsdir "$(LIMMA_QT_PLUGINSDIR)"

BIN     = $(DESTDIR)$(PREFIX)/bin
SHARE   = $(DESTDIR)$(DATADIR)
ICONS   = $(DESTDIR)$(PREFIX)/share/icons
CURSOR_THEMES = LIMMA-White LIMMA-Dark
SYSTEMD = $(DESTDIR)$(PREFIX)/lib/systemd
QSB      ?= $(or $(shell command -v qsb),/usr/lib/qt6/bin/qsb)
CMAKE_JOBS = $(or $(CMAKE_BUILD_PARALLEL_LEVEL),2)
# Make splits targets at spaces even when the recipe quotes its arguments.
empty :=
space := $(empty) $(empty)
target_path = $(subst $(space),\$(space),$(1))

CORE_BIN  = $(CARGO_TARGET_DIR)/release/limma
CORE_TARGET = $(call target_path,$(CORE_BIN))
CAPTURE_BUILD ?= $(CURDIR)/.cache/capture-build
CAPTURE_BIN = $(call target_path,$(CAPTURE_BUILD))/limma-capture-recorder
CAPTURE_DMABUF = $(call target_path,$(CAPTURE_BUILD))/dmabuf.py
SUDO_BUILD = $(CURDIR)/.cache/sudo-build
SUDO_SRC = $(wildcard sudo/*.cpp sudo/*.hpp sudo/*.in) sudo/CMakeLists.txt sudo/qmldir sudo/plugins.qmltypes
SUDO_FILES = pam_limma_sudo.so limma-sudo-broker limma-sudo qml/LIMMA/Sudo/liblimmasudoplugin.so limma-sudo-pam limma-sudo.service limma-sudo-cleanup.service
SUDO_ARTIFACTS = $(addprefix $(call target_path,$(SUDO_BUILD))/,$(SUDO_FILES))

.PHONY: paths
paths:
	python3 scripts/render-paths $(PATH_ARGS) --source "$(CURDIR)"

# The limma CLI binary (crates/), built reproducibly by scripts/core-package.py.
CARGO_HOME      ?= $(HOME)/.cargo
CARGO_TARGET_DIR ?= $(CURDIR)/.cache/target
LIMMA_PREFIX     ?= $(PREFIX)
LIMMA_DATADIR    ?= $(DATADIR)
LIMMA_LIBEXECDIR ?= $(LIBEXECDIR)
LIMMA_SYSCONFDIR ?= /etc
LIMMA_BUSCTL     ?= busctl
LIMMA_PW_CLI     ?= pw-cli
LIMMA_NIRI       ?= lili

CORE_OPTIONS = LIMMA_PREFIX="$(LIMMA_PREFIX)" LIMMA_DATADIR="$(LIMMA_DATADIR)" \
	LIMMA_LIBEXECDIR="$(LIMMA_LIBEXECDIR)" LIMMA_SYSCONFDIR="$(LIMMA_SYSCONFDIR)" \
	LIMMA_BUSCTL="$(LIMMA_BUSCTL)" LIMMA_PW_CLI="$(LIMMA_PW_CLI)" LIMMA_NIRI="$(LIMMA_NIRI)" LIMMA_XKB_RULES="$(LIMMA_XKB_RULES)"
CORE_ENV = CARGO_HOME="$(CARGO_HOME)" CARGO_TARGET_DIR="$(CARGO_TARGET_DIR)" $(CORE_OPTIONS)

.PHONY: prepare-core build-core check-core check-core-build

# Fetch only in the preparation phase; compilation and installation stay offline.
# Preparation and offline builds must use the same cache.
prepare-core:
	env $(CORE_ENV) cargo fetch --locked --target "$$(rustc --print host-tuple)"

# No live desktop or external services; socket peers and system helpers are fixtures.
check-core: paths
	env $(CORE_ENV) cargo test --locked -p limma-cli -p limma-core
	env $(CORE_ENV) cargo test --locked -p limma-cli --features test-hooks --test settings

build-core:
	env $(CORE_ENV) python scripts/core-package.py build
	@printf '%s\n' $(CORE_OPTIONS) > "$(CORE_BIN).options"

# The CLI embeds install paths. A change of prefix need not change a source timestamp.
check-core-build: $(CORE_TARGET)
	@if ! printf '%s\n' $(CORE_OPTIONS) | cmp -s - "$(CORE_BIN).options"; then \
		$(NOT_ROOT); $(MAKE) build-core; fi

CORE_SRC   = scripts/core-package.py Cargo.toml Cargo.lock $(wildcard crates/*/Cargo.toml) \
	$(shell find crates -path '*/src/*' -type f) \
	tokens.toml themes/catalog.json niri/default.kdl niri/theme.kdl niri/shell.kdl \
	hypr/hyprlock.conf qt6ct/limma.conf packaging/limma-config/kdeglobals
SHADER_SRC = $(wildcard shell/shaders/*.frag)
SHADERS    = $(patsubst shell/shaders/%,.cache/shell-shaders/%.qsb,$(SHADER_SRC))
NOT_ROOT   = if [ "$$(id -u)" = 0 ]; then \
	echo "make: $@ is missing or older than its sources. Build as your regular user:" >&2; \
	echo "    make build" >&2; exit 1; fi

.PHONY: build shell-shaders
build: paths check-core-build $(SHADERS) build-sudo build-capture build-i18n

# Qt and gettext share the locale selection and catalogue directory. The plugin
# adds QTranslator support to plain QQmlEngine without modifying Quickshell.
I18N_BUILD = $(CURDIR)/.cache/i18n-native
.PHONY: build-i18n check-i18n-build install-i18n translations-update
build-i18n:
	@$(NOT_ROOT)
	cmake -S i18n/native -B "$(I18N_BUILD)" -DCMAKE_BUILD_TYPE=Release \
		-DCMAKE_INSTALL_PREFIX="$(PREFIX)" -DLIMMA_LOCALE_DIR="$(DATADIR)/locale"
	cmake --build "$(I18N_BUILD)" --parallel "$(CMAKE_JOBS)"
	python3 i18n/catalogues.py compile

I18N_ARTIFACTS = $(addprefix $(call target_path,$(I18N_BUILD))/qml/LIMMA/I18n/,liblimmai18nplugin.so qmldir)
$(I18N_ARTIFACTS) &: $(wildcard i18n/native/*)
	$(NOT_ROOT)
	$(MAKE) build-i18n

check-i18n-build: $(I18N_ARTIFACTS)
	@if [ "$$(cat "$(I18N_BUILD)/install-paths" 2>/dev/null)" != '$(PREFIX)|$(DATADIR)/locale' ]; then \
		$(NOT_ROOT); $(MAKE) build-i18n; fi
	@if [ "$$(id -u)" != 0 ]; then python3 i18n/catalogues.py compile; \
	else python3 i18n/install.py --check-built; fi

translations-update:
	python3 i18n/catalogues.py update

install-i18n: check-i18n-build
	install -Dm644 "$(I18N_BUILD)/qml/LIMMA/I18n/liblimmai18nplugin.so" "$(DESTDIR)$(LIMMA_QMLDIR)/LIMMA/I18n/liblimmai18nplugin.so"
	install -Dm644 "i18n/native/qmldir" "$(DESTDIR)$(LIMMA_QMLDIR)/LIMMA/I18n/qmldir"
	install -Dm644 "scripts/limma_i18n.py" "$(DESTDIR)$(LIBEXECDIR)/limma_i18n.py"
	install -Dm644 "scripts/limma_i18n.py" "$(SHARE)/shell/helpers/limma_i18n.py"
	python3 i18n/install.py --destination "$(SHARE)/locale"

$(CORE_TARGET): $(CORE_SRC)
	@$(NOT_ROOT)
	$(MAKE) build-core
	touch "$@"

$(SHADERS) &: $(SHADER_SRC)
	@$(NOT_ROOT)
	@[ -x "$(QSB)" ] || { echo "make: qsb is missing ($(QSB)); install qt6-shadertools (packaging/limma-config)." >&2; exit 1; }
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
build-capture: $(CAPTURE_BIN) $(CAPTURE_DMABUF)

$(CAPTURE_BIN): capture/recorder.py
	@$(NOT_ROOT)
	install -Dm755 $< "$@"

$(CAPTURE_DMABUF): capture/dmabuf.py
	@$(NOT_ROOT)
	install -Dm644 $< "$@"

.PHONY: build-sudo check-sudo-build
build-sudo:
	@$(NOT_ROOT)
	cmake -S sudo -B "$(SUDO_BUILD)" -DCMAKE_BUILD_TYPE=RelWithDebInfo \
		-DCMAKE_INSTALL_PREFIX="$(PREFIX)" -DLIMMA_DATADIR="$(DATADIR)" -DLIMMA_LIBEXECDIR="$(LIBEXECDIR)" \
		-DQUICKSHELL_EXECUTABLE="$(LIMMA_QS)" -DNIRI_EXECUTABLE="$(PREFIX)/bin/lili" \
		-DLIMMA_PAM_MODULE="$(PREFIX)/lib/security/pam_limma_sudo.so"
	cmake --build "$(SUDO_BUILD)" --parallel "$(CMAKE_JOBS)"
	touch $(foreach file,$(SUDO_FILES),"$(SUDO_BUILD)/$(file)")

$(SUDO_ARTIFACTS) &: $(SUDO_SRC)
	@$(NOT_ROOT)
	$(MAKE) build-sudo

check-sudo-build: $(SUDO_ARTIFACTS)
	@if [ "$$(cat "$(SUDO_BUILD)/install-paths" 2>/dev/null)" != '$(PREFIX)|$(DATADIR)|$(LIBEXECDIR)' ]; then \
		$(NOT_ROOT); $(MAKE) build-sudo; fi


# Every component can be staged into its own package directory.
STAGE = python3 scripts/render-paths $(PATH_ARGS) --install "$(or $(DESTDIR),/)" \
	--core-bin "$(CORE_BIN)" --capture-build "$(CAPTURE_BUILD)" --sudo-build "$(SUDO_BUILD)" \
	--component $(patsubst install-%,%,$@)

.PHONY: install install-session install-shell install-store install-notes install-login
install: install-session install-shell install-store install-notes

install-session install-store install-notes install-login:
	$(STAGE)

install-shell: check-core-build $(SHADERS) check-sudo-build build-capture install-i18n install-cursors
	$(STAGE)
ifeq ($(DESTDIR),)
	"$(LIMMA_PYTHON)" -IB "$(BIN)/limma-shell-generations" install
endif

.PHONY: install-sudo-key
install-sudo-key: check-sudo-build
	$(STAGE)

# This theme is installed only on request. The system selects the active theme.
PLYMOUTH_SPINNER_DIR ?= /usr/share/plymouth/themes/spinner
.PHONY: install-plymouth
install-plymouth:
	python3 scripts/install-plymouth-theme --prefix "$(PREFIX)" --destdir "$(or $(DESTDIR),/)" \
		--spinner-dir "$(PLYMOUTH_SPINNER_DIR)"
	install -Dm644 plymouth/NOTICE "$(DESTDIR)$(PREFIX)/share/licenses/limma-plymouth/NOTICE"
