idf_component_register(SRCS "body_ota.c"
                       INCLUDE_DIRS "."
                       PRIV_REQUIRES app_update esp_app_format esp_hw_support mbedtls)

set(ota_key_configured 0)
set(ota_key_bytes "0")
if(DEFINED BODY_OTA_PUBLIC_KEY_FILE)
    file(READ "${BODY_OTA_PUBLIC_KEY_FILE}" ota_key_hex HEX)
    string(LENGTH "${ota_key_hex}" ota_key_length)
    if(NOT ota_key_length EQUAL 182)
        message(FATAL_ERROR "BODY_OTA_PUBLIC_KEY_FILE must contain a 91-byte P-256 DER public key")
    endif()
    string(REGEX REPLACE "(..)" "0x\\1," ota_key_bytes "${ota_key_hex}")
    set(ota_key_configured 1)
endif()
file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/ota_key.inc"
     CONTENT "static const int ota_key_configured = @ota_key_configured@;
static const unsigned char ota_key[] = {@ota_key_bytes@};
"
     @ONLY)
target_include_directories(${COMPONENT_LIB} PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
