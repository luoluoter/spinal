add_executable(body_sim main.c bmp.c serve.c)
target_link_libraries(body_sim PRIVATE body_core)
