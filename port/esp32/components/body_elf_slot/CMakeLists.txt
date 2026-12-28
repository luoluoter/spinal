idf_component_register(SRCS "body_elf_slot.c" INCLUDE_DIRS "."
                       PRIV_REQUIRES body_ota mbedtls nvs_flash esp_hw_support)

target_include_directories(${COMPONENT_LIB} PRIVATE ../../../../core)

set(release_key_configured 0)
set(release_key_bytes "0")
if(DEFINED BODY_APP_RELEASE_PUBLIC_KEY_FILE)
    file(READ "${BODY_APP_RELEASE_PUBLIC_KEY_FILE}" release_key_hex HEX)
    string(LENGTH "${release_key_hex}" release_key_length)
    if(NOT release_key_length EQUAL 182)
        message(FATAL_ERROR "BODY_APP_RELEASE_PUBLIC_KEY_FILE must be a 91-byte P-256 DER public key")
    endif()
    string(REGEX REPLACE "(..)" "0x\\1," release_key_bytes "${release_key_hex}")
    set(release_key_configured 1)
endif()
file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/release_key.inc"
     CONTENT "static const int release_key_configured = @release_key_configured@;
static const unsigned char release_key[91] = {@release_key_bytes@};
"
     @ONLY)
target_include_directories(${COMPONENT_LIB} PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
