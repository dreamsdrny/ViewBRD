cmake_minimum_required(VERSION 3.16)
project(viewbrd_renderer LANGUAGES CXX)
add_library(viewbrd_renderer SHARED renderer.cpp)
target_compile_features(viewbrd_renderer PRIVATE cxx_std_17)
if(MSVC)
    target_compile_options(viewbrd_renderer PRIVATE /O2 /W4)
else()
    target_compile_options(viewbrd_renderer PRIVATE -O3 -Wall -Wextra)
endif()
set_target_properties(viewbrd_renderer PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_SOURCE_DIR}/../build"
    LIBRARY_OUTPUT_DIRECTORY "${CMAKE_SOURCE_DIR}/../build")

# Standalone GPL Allegro parser. No installed KiCad/Cadence/wxWidgets required.
set(ALLEGRO_SOURCE "${CMAKE_SOURCE_DIR}/../third_party/kicad_allegro")
find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(ALLEGRO_PARSER_COMPAT "${CMAKE_CURRENT_BINARY_DIR}/viewbrd_allegro_parser.cpp")
add_custom_command(OUTPUT "${ALLEGRO_PARSER_COMPAT}"
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/allegro/parser_compat.py"
        "${ALLEGRO_SOURCE}/convert/allegro_parser.cpp" "${ALLEGRO_PARSER_COMPAT}"
    DEPENDS "${ALLEGRO_SOURCE}/convert/allegro_parser.cpp" "${CMAKE_SOURCE_DIR}/allegro/parser_compat.py"
    VERBATIM)
add_executable(viewbrd_allegro
    allegro/main.cpp
    "${ALLEGRO_PARSER_COMPAT}"
    "${ALLEGRO_SOURCE}/convert/allegro_db.cpp")
target_include_directories(viewbrd_allegro PRIVATE allegro/compat "${ALLEGRO_SOURCE}")
target_compile_features(viewbrd_allegro PRIVATE cxx_std_20)
set_target_properties(viewbrd_allegro PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_SOURCE_DIR}/../build")
