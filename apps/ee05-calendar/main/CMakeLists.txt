idf_component_register(SRCS "calendar.c" INCLUDE_DIRS "../../../port/xiao_s3_ee05/main")

option(EE05_DAILY_LAYOUT "Draw the daily date card" OFF)
if(EE05_DAILY_LAYOUT)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE EE05_DAILY_LAYOUT)
endif()
