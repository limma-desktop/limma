# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
# Sourced by the session wrapper before both manager import and compositor exec.
# Only refresh values previously set by this policy. Preserve profile overrides.
limma_nvidia_clear_defaults() {
    local name marker
    for name in NVD_BACKEND LIBVA_DRIVER_NAME __GLX_VENDOR_LIBRARY_NAME; do
        marker=LIMMA_NVIDIA_AUTO_$name
        if [[ -v $marker && ${!name-} == "${!marker}" ]]; then
            unset "$name"
        fi
        unset "$marker"
    done
}

limma_nvidia_clear_defaults
while IFS='=' read -r limma_nv_name limma_nv_value; do
    case "$limma_nv_name" in
        NVD_BACKEND|LIBVA_DRIVER_NAME|__GLX_VENDOR_LIBRARY_NAME)
            if [[ ! -v $limma_nv_name ]]; then
                export "$limma_nv_name=$limma_nv_value"
                export "LIMMA_NVIDIA_AUTO_$limma_nv_name=$limma_nv_value"
            fi ;;
    esac
done < <(/usr/bin/python3 -IB /usr/lib/limma/nvidia/runtime.py environment)
unset limma_nv_name limma_nv_value

limma_nvidia_clear_activation() {
    local name marker
    local -a clear=()
    for name in NVD_BACKEND LIBVA_DRIVER_NAME __GLX_VENDOR_LIBRARY_NAME; do
        marker=LIMMA_NVIDIA_AUTO_$name
        clear+=("$marker")
        # An explicit login value can be empty or match an automatic choice.
        if [[ ! -v $name || -v $marker ]]; then
            clear+=("$name")
        fi
    done
    systemctl --user unset-environment "${clear[@]}"
}
