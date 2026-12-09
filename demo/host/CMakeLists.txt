cmake_minimum_required(VERSION 3.13)
if(NOT DEFINED PICO_SDK_PATH)
    set(PICO_SDK_PATH "$ENV{PICO_SDK_PATH}")
endif()
include(${PICO_SDK_PATH}/external/pico_sdk_import.cmake)
project(protocol_demo_host C CXX ASM)
set(CMAKE_C_STANDARD 11)
pico_sdk_init()
find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(GENERATED_DIR ${CMAKE_CURRENT_BINARY_DIR}/generated)
add_custom_command(OUTPUT ${GENERATED_DIR}/breakpoint_program.h
    COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_LIST_DIR}/generate_program.py
            ${GENERATED_DIR}/breakpoint_program.h
    DEPENDS generate_program.py ../../tools/protocol_program.py
    VERBATIM)
add_executable(protocol_demo_host main.c protocol_host.c
    ${GENERATED_DIR}/breakpoint_program.h)
target_include_directories(protocol_demo_host PRIVATE ${GENERATED_DIR})
target_link_libraries(protocol_demo_host pico_stdlib hardware_i2c hardware_sync)
target_compile_options(protocol_demo_host PRIVATE -Wall -Wextra -Werror)
pico_enable_stdio_usb(protocol_demo_host 1)
pico_enable_stdio_uart(protocol_demo_host 0)
pico_add_extra_outputs(protocol_demo_host)
