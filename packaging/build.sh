#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: packaging/build.sh [--syncdeps] [RECIPE ...]

Run as an ordinary user with base-devel and git installed.
With no recipe names, build the desktop, login and authorization packages.
Request limma-plymouth by name to build the optional startup theme separately.
The desktop installer leaves the theme and boot settings alone.
Use --syncdeps to let makepkg install and remove missing build dependencies.
Set PKGDEST to choose the output directory and LIMMA_JOBS to limit parallelism.

Preview with packaging/desktop check
Install with sudo packaging/desktop install
For a custom PKGDEST, pass the directory after check or install.
Remove with sudo packaging/desktop remove
EOF
}

recipes=(limma-portal limma-quickshell lili limma-font-iosevka limma-themes limma-config limma-desktop)
options=()
while (( $# )); do
    case "$1" in
        -h|--help) usage; exit 0 ;;
        --syncdeps) options=(--syncdeps --rmdeps) ;;
        -*) usage >&2; exit 2 ;;
        *) break ;;
    esac
    shift
done
if (( EUID == 0 )); then
    printf 'Run the build as an ordinary user.\n' >&2
    exit 1
fi
if (( $# )); then
    available=("${recipes[@]}" limma-plymouth)
    for name in "$@"; do
        if [[ " ${available[*]} " != *" $name "* || $name == *[[:space:]]* ]]; then
            printf 'Unknown package recipe: %s\n' "$name" >&2
            exit 2
        fi
    done
    recipes=("$@")
fi

root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
if ! command -v makepkg >/dev/null || ! command -v fakeroot >/dev/null; then
    printf 'Install the build tools with sudo pacman -S --needed base-devel git\n' >&2
    exit 1
fi
if [[ " ${recipes[*]} " == *" limma-config "* ]] &&
   ! git -C "$root" cat-file -e HEAD:packaging/limma-config/PKGBUILD 2>/dev/null; then
    printf '%s\n' 'The desktop components are built from a Git checkout.' \
        'Install git, then run git clone https://github.com/limma-desktop/limma and build from that directory.' >&2
    exit 1
fi
export LIMMA_JOBS=${LIMMA_JOBS:-2}
if [[ ! $LIMMA_JOBS =~ ^[1-9][0-9]*$ ]]; then
    printf 'LIMMA_JOBS must be a positive integer.\n' >&2
    exit 2
fi
export CMAKE_BUILD_PARALLEL_LEVEL=$LIMMA_JOBS CARGO_BUILD_JOBS=$LIMMA_JOBS
export RUST_TEST_THREADS=$LIMMA_JOBS RAYON_NUM_THREADS=$LIMMA_JOBS
export MAKEFLAGS="-j$LIMMA_JOBS" PKGEXT=.pkg.tar.zst
mkdir -p -- "${PKGDEST:-$root/build/packages}" "${SRCDEST:-$root/build/sources}" "${BUILDDIR:-$root/build/work}"
PKGDEST=$(realpath -- "${PKGDEST:-$root/build/packages}")
SRCDEST=$(realpath -- "${SRCDEST:-$root/build/sources}")
BUILDDIR=$(realpath -- "${BUILDDIR:-$root/build/work}")
export PKGDEST SRCDEST BUILDDIR

for index in "${!recipes[@]}"; do
    name=${recipes[index]}
    cd "$root/packaging/$name"
    flags=("${options[@]}")
    if [[ $name == limma-desktop ]]; then
        # The empty metapackage lists local packages that are installed together later.
        flags=(--nodeps)
    fi
    if makepkg --force --cleanbuild "${flags[@]}"; then
        continue
    else
        status=$?
        {
            printf '\nBuild stopped at %s. After fixing the error, continue from the checkout with\n' "$name"
            overrides=()
            if [[ $PKGDEST != "$root/build/packages" ]]; then overrides+=("PKGDEST=$PKGDEST"); fi
            if [[ $SRCDEST != "$root/build/sources" ]]; then overrides+=("SRCDEST=$SRCDEST"); fi
            if [[ $BUILDDIR != "$root/build/work" ]]; then overrides+=("BUILDDIR=$BUILDDIR"); fi
            if [[ $LIMMA_JOBS != 2 ]]; then overrides+=("LIMMA_JOBS=$LIMMA_JOBS"); fi
            printf '    '
            if (( ${#overrides[@]} )); then printf '%q ' env "${overrides[@]}"; fi
            printf 'packaging/build.sh'
            if (( ${#options[@]} )); then printf ' --syncdeps'; fi
            printf ' %s' "${recipes[@]:index}"
            printf '\n'
        } >&2
        exit "$status"
    fi
done
printf 'Packages built in %s\n' "$PKGDEST"
