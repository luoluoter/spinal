idf_component_register(SRCS "pointer.c")
if(POINTER_GAME_ELF)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE POINTER_GAME_ELF=1)
endif()
