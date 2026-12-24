cmake_minimum_required(VERSION 3.16)

project(mpv-kmp-jni CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# The JNI bridge is the single shared library for this platform. The merged
# static archive (mpv + FFmpeg + libass + libplacebo + static dependencies)
# built by native/build_mpv.py is linked into it directly; no libmpv shared
# library is loaded at runtime.
if(NOT DEFINED MPV_SOURCE_DIR)
    set(MPV_SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../mpv")
endif()
if(NOT DEFINED MPV_STATIC_LIBRARY)
    message(FATAL_ERROR "MPV_STATIC_LIBRARY must point at the merged static libmpv.a")
endif()
if(NOT EXISTS "${MPV_STATIC_LIBRARY}")
    message(FATAL_ERROR "MPV_STATIC_LIBRARY does not exist: ${MPV_STATIC_LIBRARY}")
endif()

add_library(mpv_jni SHARED mpv_jni.cpp)
set_target_properties(mpv_jni PROPERTIES OUTPUT_NAME mpv_jni)
target_include_directories(mpv_jni PRIVATE
    ${MPV_SOURCE_DIR}/include
    ${CMAKE_CURRENT_SOURCE_DIR}
)
target_link_libraries(mpv_jni PRIVATE "${MPV_STATIC_LIBRARY}")

if(ANDROID_JNI)
    # The NDK sysroot ships jni.h on the default include path.
elseif(JNI_INCLUDE_DIR)
    target_include_directories(mpv_jni PRIVATE ${JNI_INCLUDE_DIR})
else()
    find_package(JNI REQUIRED)
    target_include_directories(mpv_jni PRIVATE ${JNI_INCLUDE_DIRS})
endif()
if(JNI_INCLUDE_DIR_PLATFORM)
    target_include_directories(mpv_jni PRIVATE ${JNI_INCLUDE_DIR_PLATFORM})
endif()

if(APPLE)
    target_link_libraries(mpv_jni PRIVATE
        "-framework CoreFoundation"
        "-framework CoreAudio"
        "-framework AudioUnit"
        "-framework AudioToolbox"
        "-framework ApplicationServices"
        "-framework CoreText"
        "-liconv"
        "-lm"
        "-lpthread"
        "-ldl"
    )
elseif(ANDROID)
    target_link_libraries(mpv_jni PRIVATE
        android
        log
        OpenSLES
        dl
        m
    )
    # Android 15+ devices can use 16 KiB pages; ELF segments must be aligned
    # accordingly or the loader rejects the library.
    target_link_options(mpv_jni PRIVATE
        "-Wl,-z,max-page-size=16384"
        "-Wl,-z,common-page-size=16384"
        "-s"
    )
elseif(WIN32)
    target_link_libraries(mpv_jni PRIVATE
        ws2_32 bcrypt secur32 ncrypt crypt32
        ole32 oleaut32 uuid strmiids avrt winmm ntdll
        user32 gdi32 shcore dwmapi pathcch uxtheme version imm32
        shell32 shlwapi dwrite ksuser winpthread
    )
    target_link_options(mpv_jni PRIVATE -static -static-libgcc -static-libstdc++ -s)
    set_target_properties(mpv_jni PROPERTIES PREFIX "")
else()
    target_link_libraries(mpv_jni PRIVATE m dl pthread rt)
    target_link_options(mpv_jni PRIVATE -static-libgcc -static-libstdc++)
endif()
