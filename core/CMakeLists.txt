if(DEFINED ENV{IDF_PATH})
    # ESP-IDF 组件接入(真机 port):core 全量进固件,宿主测试走 else 分支
    idf_component_register(SRCS "frame.c" "fb.c" "msg.c" "stream.c" "session.c" "app_runtime.c"
                           INCLUDE_DIRS "." PRIV_REQUIRES esp_app_format)
else()
    add_library(body_core STATIC frame.c fb.c msg.c stream.c session.c app_runtime.c)
    target_include_directories(body_core PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})

    foreach(t test_frame test_fb test_msg test_stream test_app_runtime test_feetech_frame test_lcd147_recovery)
        add_executable(${t} test/${t}.c)
        target_compile_options(${t} PRIVATE "$<IF:$<C_COMPILER_ID:MSVC>,/UNDEBUG,-UNDEBUG>")
        if(NOT t STREQUAL "test_feetech_frame") # 帧编码测试自带被测函数,不依赖 body_core
            target_link_libraries(${t} body_core)
        endif()
        add_test(NAME ${t} COMMAND ${t})
    endforeach()
endif()
