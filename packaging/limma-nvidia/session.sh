# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
# Sourced by the session wrapper before both manager import and compositor exec.
# Only refresh values previously set by this policy. Preserve profile overrides.
for limma_nv_name in NVD_BACKEND LIBVA_DRIVER_NAME __GLX_VENDOR_LIBRARY_NAME; do
    limma_nv_marker=LIMMA_NVIDIA_AUTO_$limma_nv_name
    if [[ -v $limma_nv_marker && ${!limma_nv_name-} == "${!limma_nv_marker}" ]]; then
        unset "$limma_nv_name"
    fi
    unset "$limma_nv_marker"
done
while IFS='=' read -r limma_nv_name limma_nv_value; do
    case "$limma_nv_name" in
        NVD_BACKEND|LIBVA_DRIVER_NAME|__GLX_VENDOR_LIBRARY_NAME)
            if [[ ! -v $limma_nv_name ]]; then
                export "$limma_nv_name=$limma_nv_value"
                export "LIMMA_NVIDIA_AUTO_$limma_nv_name=$limma_nv_value"
            fi ;;
    esac
done < <(/usr/bin/python3 -I /usr/lib/limma/nvidia/runtime.py environment)
unset limma_nv_name limma_nv_value limma_nv_marker

limma_nvidia_clear_activation() {
    systemctl --user unset-environment NVD_BACKEND LIBVA_DRIVER_NAME __GLX_VENDOR_LIBRARY_NAME \
        LIMMA_NVIDIA_AUTO_NVD_BACKEND LIMMA_NVIDIA_AUTO_LIBVA_DRIVER_NAME \
        LIMMA_NVIDIA_AUTO___GLX_VENDOR_LIBRARY_NAME
}
