cmake_minimum_required(VERSION 3.16)
project(body C)

set(CMAKE_C_STANDARD 17)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

if(NOT MSVC)
    add_compile_options(-Wall -Wextra -Werror)
endif()

enable_testing()
add_subdirectory(core)
add_subdirectory(port/sim)
# port/xiao_s3_lcd147 是 ESP-IDF 独立工程,不进宿主构建(idf.py -C 构建它)
