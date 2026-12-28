idf_component_register(SRCS "main.c" "owner_reset.c" "ee05_apps.c" "wallpaper_store.c" "reader_store.c" "ee05_menu.c" "ee05_settings.c" "calendar_clock.c" "panel.c" "sensors.c"
                             "link.c" "link_serial.c" "link_wifi.c" "link_ble.c" "nerve.c" "phone_setup.c"
                       INCLUDE_DIRS "." "../../../apps/ee05-wallpaper/main" "../../../apps/ee05-reader/main"
                       PRIV_REQUIRES mbedtls core body_elf_slot body_ota body_cloud_ota esp_hw_support driver nvs_flash esp_wifi esp_netif
                                     esp_event log esp_driver_usb_serial_jtag
                                     esp_adc esp_timer app_update esp_partition esp_rom bt)

string(TIMESTAMP EE05_BUILD_EPOCH "%s" UTC)
set(EE05_CALENDAR_TZ_MINUTES 480 CACHE STRING "EE05 calendar fixed UTC offset in minutes")
if(NOT EE05_CALENDAR_TZ_MINUTES MATCHES "^-?[0-9]+$" OR
   EE05_CALENDAR_TZ_MINUTES LESS -720 OR EE05_CALENDAR_TZ_MINUTES GREATER 840)
    message(FATAL_ERROR "EE05_CALENDAR_TZ_MINUTES must be a UTC offset in minutes")
endif()
target_compile_definitions(${COMPONENT_LIB} PRIVATE EE05_BUILD_EPOCH=${EE05_BUILD_EPOCH}
                          EE05_CALENDAR_TZ_MINUTES=${EE05_CALENDAR_TZ_MINUTES})

if(CONFIG_BODY_EE05_CLOUD_OTA)
    if(NOT EXISTS "${BODY_EE05_CLOUD_OTA_CONFIG_DIR}/ee05_ota_deployment.h")
        message(FATAL_ERROR "BODY_EE05_CLOUD_OTA_CONFIG_DIR must contain ee05_ota_deployment.h")
    endif()
    target_include_directories(${COMPONENT_LIB} PRIVATE "${BODY_EE05_CLOUD_OTA_CONFIG_DIR}")
endif()

if(BODY_EE05_PHONE_SDK)
    if(CONFIG_BODY_EE05_CLOUD_OTA OR CONFIG_BODY_WIFI_SSID OR CONFIG_BODY_WIFI_PASS)
        message(FATAL_ERROR "Phone SDK cannot contain deployment credentials")
    endif()
    target_sources(${COMPONENT_LIB} PRIVATE mobile_program.S)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE EE05_PHONE_SDK=1)
endif()
