set(lens_sources)
if(CONFIG_BODY_WATCHER_LENS_ENABLE)
    list(APPEND lens_sources "watcher_lens.c" "../../xiao_s3_cam/main/camera_preview.c"
         "../../esp32/camera_pair_radio.c" "../../../core/camera_pair_marker.c")
endif()
set(voice_sources)
if(CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE)
    list(APPEND voice_sources "home_voice.c" "watcher_face.c" "standby.c")
endif()
if(CONFIG_BODY_WATCHER_REMOTE_OTA)
    list(APPEND voice_sources "remote_ota.c")
endif()
idf_component_register(SRCS ${voice_sources} ${lens_sources} "../../../core/app_runtime.c" "watcher_app.c" "watcher_canvas.c" "watcher_display.c" "main.c" "input.c" "voice.c" "vision.c" "peripherals.c" "network.c"
                       PRIV_REQUIRES esp_http_client esp_http_server body_elf_slot body_ota body_cloud_ota espressif__elf_loader core watcher_bsp esp_driver_uart esp_hw_support esp_rom app_update sscma_client esp_driver_i2c esp_driver_gpio led_strip esp_wifi esp_event esp_netif bt nvs_flash espressif__cjson esp_jpeg mbedtls lwip)

target_include_directories(${COMPONENT_LIB} PRIVATE ../../../apps/watcher-message)

if(CONFIG_BODY_WATCHER_LENS_ENABLE)
    target_include_directories(${COMPONENT_LIB} PRIVATE . ../../xiao_s3_cam/main ../../esp32)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE BODY_LENS_WATCHER=1
        CONFIG_BODY_CAM_PREVIEW_SSID="" CONFIG_BODY_CAM_PREVIEW_PASSWORD="" CONFIG_BODY_PREVIEW_TOKEN="")
endif()

if(CONFIG_BODY_WATCHER_REMOTE_OTA)
    if(NOT EXISTS "${BODY_WATCHER_OTA_CONFIG_DIR}/watcher_ota_deployment.h")
        message(FATAL_ERROR "BODY_WATCHER_OTA_CONFIG_DIR must contain watcher_ota_deployment.h")
    endif()
    target_include_directories(${COMPONENT_LIB} PRIVATE "${BODY_WATCHER_OTA_CONFIG_DIR}")
endif()


if(CONFIG_BODY_WATCHER_HOME_VOICE_ENABLE)
    file(STRINGS "$ENV{BODY_HOME_AI_URL_FILE}" voice_base LIMIT_COUNT 1)
    if(NOT voice_base MATCHES "^https?://[A-Za-z0-9.:-]+/[A-Za-z0-9._/-]*/$")
        message(FATAL_ERROR "Set BODY_HOME_AI_URL_FILE to a private file with the API base URL ending in /")
    endif()
    target_compile_definitions(${COMPONENT_LIB} PRIVATE BODY_HOME_AI_BASE="${voice_base}")
    target_add_binary_data(${COMPONENT_LIB} "../assets/watcher_glyphs.bin" BINARY)
    target_add_binary_data(${COMPONENT_LIB} "../assets/watcher_dog_frames.bin" BINARY)
    target_add_binary_data(${COMPONENT_LIB} "../assets/watcher_bark.pcm" BINARY)
    target_add_binary_data(${COMPONENT_LIB} "../assets/OFL-watcher-caption.txt" TEXT)
endif()
