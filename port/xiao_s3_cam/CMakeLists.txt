# ESP-IDF 工程入口。XIAO ESP32S3(Sense 相机,无屏)视觉获取设备。
# 构建（ESP-IDF 主机）:source ~/esp/esp-idf-v5.5.3/export.sh && idf.py -C port/xiao_s3_cam build
# 烧录纪律:只 esptool 写 ota_0(0x1A0000)+ otatool 切换;factory 槽是救砖底座,永不触碰。
cmake_minimum_required(VERSION 3.16)
set(EXTRA_COMPONENT_DIRS ${CMAKE_CURRENT_LIST_DIR}/../esp32/components/body_ota
                         ${CMAKE_CURRENT_LIST_DIR}/../esp32/components/body_elf_slot
                         ${CMAKE_CURRENT_LIST_DIR}/../esp32/components/body_cloud_ota)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(body_xiao_s3_cam)
