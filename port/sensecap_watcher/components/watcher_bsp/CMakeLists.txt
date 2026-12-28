idf_component_register(
    SRCS "src/bsp_display.c" "src/bsp_io_expander.c" "src/bsp_knob.c" "src/bsp_touch.c" "src/bsp_audio.c" "src/bsp_camera.c" "src/bsp_battery.c" "src/bsp_sdcard.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_driver_i2c esp_driver_ledc esp_driver_pcnt esp_driver_i2s esp_codec_dev esp_lcd
             esp_lcd_spd2010 esp_lcd_touch esp_lcd_touch_spd2010 sdmmc
    PRIV_REQUIRES freertos log esp_driver_gpio esp_driver_spi esp_adc fatfs sscma_client)
