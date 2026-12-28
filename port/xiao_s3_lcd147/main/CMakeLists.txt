idf_component_register(SRCS "../../esp32/camera_pair_radio.c" "main.c" "panel.c" "sdcard.c" "camera_store.c" "camera_share.c" "touch.c" "sensors.c" "ui.c"
                             "network_onboarding.c" "link.c" "link_serial.c" "link_wifi.c" "recovery.c" "board_app.c" "spectrum_elf.c" "pointer_slot.c" "canvas_elf.c" "preview_app.c" "hwcheck_elf.c" "time_stop_elf.c" "pointer_app.c" "pointer_ble.c"
                       INCLUDE_DIRS ""
                       PRIV_REQUIRES core driver nvs_flash esp_wifi esp_netif
                                     esp_event log esp_driver_usb_serial_jtag
                                     esp_driver_i2s esp_driver_i2c esp_driver_ledc spiffs mbedtls esp_adc esp_timer app_update esp_app_format body_ota body_cloud_ota body_elf_slot bt lwip
                                     fatfs esp_driver_sdspi sdmmc esp_http_server)

target_include_directories(${COMPONENT_LIB} PRIVATE ../../../apps/lcd-pointer/board ../../../apps/spectrum/board ../../../apps/camera-preview/board ../../../apps/hwcheck/board ../../../apps/time-stop/board ../../esp32)

if(NOT CONFIG_BT_NIMBLE_ENABLED)
    message(FATAL_ERROR "LCD147 requires NimBLE. Regenerate sdkconfig from sdkconfig.defaults.")
endif()

if(CONFIG_BODY_LCD147_CLOUD_OTA)
    if(NOT EXISTS "${BODY_LCD147_CLOUD_OTA_CONFIG_DIR}/lcd147_ota_deployment.h")
        message(FATAL_ERROR "BODY_LCD147_CLOUD_OTA_CONFIG_DIR must contain lcd147_ota_deployment.h")
    endif()
    target_include_directories(${COMPONENT_LIB} PRIVATE "${BODY_LCD147_CLOUD_OTA_CONFIG_DIR}")
endif()

if(BODY_LCD147_PEN_DEMO)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE BODY_LCD147_PEN_DEMO=1)
endif()
