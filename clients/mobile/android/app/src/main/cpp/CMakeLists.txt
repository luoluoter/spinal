cmake_minimum_required(VERSION 3.22)
project(body_ee05_flasher C)

include(FetchContent)
set(PORT USER_DEFINED)
set(SERIAL_FLASHER_LOG_LEVEL ERROR)
FetchContent_Declare(
    esp_serial_flasher
    URL https://codeload.github.com/espressif/esp-serial-flasher/tar.gz/0f001d25a81110ed73d4ca9c14a7ed7a4b608fc9
    URL_HASH SHA256=ce831ac24ea86c05fe97f1c1c2dcfa2755255d2bc5b7b9e28abb6205ff7f7626
)
FetchContent_MakeAvailable(esp_serial_flasher)

add_library(body_ee05_flasher SHARED ee05_flasher.c)
target_compile_options(body_ee05_flasher PRIVATE -Wall -Wextra -Werror)
target_link_libraries(body_ee05_flasher PRIVATE flasher z)
