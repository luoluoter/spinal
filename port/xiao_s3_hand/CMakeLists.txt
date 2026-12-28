# ESP-IDF 工程入口:xiao_s3_hand(soarm 机械手控制板)。
# 构建:source ~/esp/esp-idf-v5.5.3/export.sh && idf.py -C port/xiao_s3_hand build
set(EXTRA_COMPONENT_DIRS ${CMAKE_CURRENT_LIST_DIR}/../../core)
cmake_minimum_required(VERSION 3.16)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(body_xiao_s3_hand)
