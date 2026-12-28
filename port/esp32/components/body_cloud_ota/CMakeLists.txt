idf_component_register(SRCS "body_cloud_ota.c"
                       INCLUDE_DIRS "."
                       PRIV_REQUIRES body_ota app_update esp_app_format esp_http_client
                                     esp_hw_support esp_timer mbedtls nvs_flash)
