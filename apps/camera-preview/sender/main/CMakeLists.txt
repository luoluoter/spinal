idf_component_register(SRCS "sender.c" INCLUDE_DIRS "..")
if(CAMERA_ECONOMY)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE CAMERA_ECONOMY=1)
endif()
