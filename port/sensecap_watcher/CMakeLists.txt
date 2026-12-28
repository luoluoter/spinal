cmake_minimum_required(VERSION 3.16)
set(EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/../../core"
    "${CMAKE_CURRENT_LIST_DIR}/../esp32/components/body_ota"
    "${CMAKE_CURRENT_LIST_DIR}/../esp32/components/body_cloud_ota"
    "${CMAKE_CURRENT_LIST_DIR}/../esp32/components/body_elf_slot")
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(body_sensecap_watcher)
