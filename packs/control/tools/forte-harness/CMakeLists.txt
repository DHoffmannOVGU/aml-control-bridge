# Builds 4diac FORTE with the C++ that amlbridge.genforte wrote for the
# generated function block types. Used by the headless runtime test.
#
#   cmake -S tools/forte-harness -B build/forte -G Ninja \
#         -DFORTE_SOURCE_DIR=/path/to/4diac-forte -DAMLBRIDGE_GENERATED_DIR=/path/to/genforte-output
cmake_minimum_required(VERSION 3.30)
project(amlbridge_forte_harness LANGUAGES C CXX)

set(FORTE_SOURCE_DIR "" CACHE PATH "4diac FORTE source tree (tested with 3.3.0)")
set(AMLBRIDGE_GENERATED_DIR "" CACHE PATH "Output folder of amlbridge.genforte")
if(NOT FORTE_SOURCE_DIR OR NOT AMLBRIDGE_GENERATED_DIR)
  message(FATAL_ERROR "Set FORTE_SOURCE_DIR and AMLBRIDGE_GENERATED_DIR")
endif()

set(FORTE_ARCHITECTURE "Posix" CACHE STRING "")
set(FORTE_COM_ETH ON CACHE BOOL "")
set(FORTE_COM_FBDK ON CACHE BOOL "")
set(FORTE_COM_LOCAL ON CACHE BOOL "")
set(FORTE_MODULE_CONVERT ON CACHE BOOL "")
set(FORTE_MODULE_IEC61131 ON CACHE BOOL "")
set(FORTE_MODULE_UTILS ON CACHE BOOL "")

add_subdirectory(${FORTE_SOURCE_DIR} forte)
include(${AMLBRIDGE_GENERATED_DIR}/sources.cmake)
target_sources(forte PRIVATE ${AMLBRIDGE_FORTE_SOURCES})
target_include_directories(forte PRIVATE ${AMLBRIDGE_FORTE_INCLUDE})
