# ESP-IDF 工程入口。宿主 CI/sim 构建不含本目录。
# 构建（ESP-IDF 主机）:source ~/esp/esp-idf-v5.5.3/export.sh && idf.py -C port/xiao_s3_lcd147 build
# 烧录纪律:只 esptool 写 ota_0(0x300000)+ otatool 切换;factory 槽是救砖底座,永不触碰。
set(EXTRA_COMPONENT_DIRS ${CMAKE_CURRENT_LIST_DIR}/../../core
                         ${CMAKE_CURRENT_LIST_DIR}/../esp32/components/body_ota
                         ${CMAKE_CURRENT_LIST_DIR}/../esp32/components/body_cloud_ota
                         ${CMAKE_CURRENT_LIST_DIR}/../esp32/components/body_elf_slot)
# 本地凭据(sdkconfig.local,gitignored)合入构建 —— 无此行则 local 永不生效
if(EXISTS ${CMAKE_CURRENT_LIST_DIR}/sdkconfig.local)
    set(SDKCONFIG_DEFAULTS "sdkconfig.defaults;${CMAKE_CURRENT_LIST_DIR}/sdkconfig.local")
endif()
cmake_minimum_required(VERSION 3.16)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(body_xiao_s3_lcd147)
