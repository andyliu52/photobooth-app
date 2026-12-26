# Builds the helper process used by the camera backend "Sony (USB)".
#
# Sony's Camera Remote SDK is not part of this project. Use build.ps1 on Windows, it finds everything in the SDK.
# To build with the simulated camera instead: cmake -S . -B build -DSONY_MOCK_SDK=ON

cmake_minimum_required(VERSION 3.16)
project(sony_remote_helper LANGUAGES CXX)

option(SONY_MOCK_SDK "Use a simulated camera instead of Sony's SDK" OFF)
set(SONY_SDK_INCLUDE_DIR "" CACHE PATH "Folder with CameraRemote_SDK.h")
set(SONY_SDK_LIB_DIR "" CACHE PATH "Folder with Cr_Core.lib, Cr_Core.dll and CrAdapter")

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
find_package(Threads REQUIRED)

add_executable(sony_remote_helper main.cpp)
target_link_libraries(sony_remote_helper PRIVATE Threads::Threads)

if(WIN32)
  # Sony's CrChar is a wide character only if UNICODE is defined
  target_compile_definitions(sony_remote_helper PRIVATE UNICODE _UNICODE)
  target_link_libraries(sony_remote_helper PRIVATE shell32)
endif()
if(MSVC)
  target_compile_options(sony_remote_helper PRIVATE /utf-8 /EHsc /W3)
  target_compile_definitions(sony_remote_helper PRIVATE _CRT_SECURE_NO_WARNINGS _CRT_NONSTDC_NO_WARNINGS)
else()
  target_compile_options(sony_remote_helper PRIVATE -Wall -Wextra)
endif()

if(SONY_MOCK_SDK)
  target_sources(sony_remote_helper PRIVATE mock_sdk/mock_sdk.cpp)
  target_include_directories(sony_remote_helper PRIVATE mock_sdk)
else()
  if(NOT EXISTS "${SONY_SDK_INCLUDE_DIR}/CameraRemote_SDK.h")
    message(FATAL_ERROR "SONY_SDK_INCLUDE_DIR needs to be the folder with CameraRemote_SDK.h, see README.md")
  endif()
  find_library(SONY_SDK_CORE NAMES Cr_Core HINTS "${SONY_SDK_LIB_DIR}" NO_DEFAULT_PATH REQUIRED)
  target_include_directories(sony_remote_helper PRIVATE "${SONY_SDK_INCLUDE_DIR}" "${SONY_SDK_INCLUDE_DIR}/..")
  target_link_libraries(sony_remote_helper PRIVATE "${SONY_SDK_CORE}")
endif()
