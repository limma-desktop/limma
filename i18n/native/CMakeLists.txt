# Copyright (C) 2026 Artur Yakymenko
# SPDX-License-Identifier: GPL-3.0-or-later
cmake_minimum_required(VERSION 3.25)
project(limma_i18n LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
find_package(Qt6 REQUIRED COMPONENTS Core Qml WaylandClientPrivate)
find_package(ICU REQUIRED COMPONENTS i18n uc)
set(LIMMA_LOCALE_DIR "${CMAKE_INSTALL_PREFIX}/share/limma/locale" CACHE PATH "Message catalogues")
add_library(limmai18nplugin MODULE plugin.cpp)
set_target_properties(limmai18nplugin PROPERTIES AUTOMOC ON
    LIBRARY_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/qml/LIMMA/I18n")
target_link_libraries(limmai18nplugin PRIVATE Qt6::Core Qt6::Qml Qt6::WaylandClientPrivate ICU::i18n ICU::uc)
target_compile_definitions(limmai18nplugin PRIVATE LIMMA_LOCALE_DIR="${LIMMA_LOCALE_DIR}")
target_compile_options(limmai18nplugin PRIVATE -Wall -Wextra -Wpedantic -Werror)
configure_file(qmldir "${CMAKE_CURRENT_BINARY_DIR}/qml/LIMMA/I18n/qmldir" COPYONLY)
file(GENERATE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/install-paths"
    CONTENT "${CMAKE_INSTALL_PREFIX}|${LIMMA_LOCALE_DIR}\n")
