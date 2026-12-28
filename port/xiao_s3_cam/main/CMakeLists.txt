idf_component_register(SRCS "../../../core/app_runtime.c" "../../../core/camera_pair_marker.c" "../../esp32/camera_pair_radio.c" "main.c" "camera_app.c" "camera_preview.c"
                       INCLUDE_DIRS "."
                       PRIV_REQUIRES esp_app_format esp32-camera esp_timer driver esp_driver_usb_serial_jtag body_ota body_elf_slot body_cloud_ota nvs_flash esp_wifi esp_event esp_netif lwip mbedtls)

target_include_directories(${COMPONENT_LIB} PRIVATE ../../../apps/camera-preview/sender ../../../core ../../esp32)

if(CONFIG_BODY_CAM_CLOUD_OTA)
    if(NOT EXISTS "${BODY_CAM_CLOUD_OTA_CONFIG_DIR}/cam_ota_deployment.h")
        message(FATAL_ERROR "BODY_CAM_CLOUD_OTA_CONFIG_DIR must contain cam_ota_deployment.h")
    endif()
    target_include_directories(${COMPONENT_LIB} PRIVATE "${BODY_CAM_CLOUD_OTA_CONFIG_DIR}")
endif()
