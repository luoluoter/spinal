idf_component_register(SRCS "main.c" "sticky_board.cpp" "sticky_apps.c" "sticky_ble.c"
    INCLUDE_DIRS "." "${CMAKE_CURRENT_LIST_DIR}/../../../apps/sticky-wordcards"
    PRIV_REQUIRES core body_ota body_elf_slot elf_loader seeed_epaper gt911 bq27220 pcf8563
      esp_driver_gpio esp_driver_i2c esp_driver_i2s esp_driver_ledc esp_driver_spi
      esp_driver_uart esp_timer esp_app_format esp_partition esp_rom esp_wifi esp_netif esp_event nvs_flash fatfs sdmmc bt)
