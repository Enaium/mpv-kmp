# Repository guide for coding agents

## Overview

`mpv-kmp` is a Kotlin Multiplatform binding for libmpv 0.42.0
(`b0841e8c4d156b8403dc1876c4cbd9011eb583f3`, git submodule `mpv/`).
The library version is `<kmp-version>-fixed.<libmpv-version>`; bump the
left-hand revision when publishing a new build (currently `1.0.4-fixed.0.42.0`
in `build.gradle.kts`).

## Project layout

```
mpv/                     pinned mpv 0.42.0 source (headers + static build)
native/                  static libmpv/dependency build script + macOS/Linux compat shims
mpv-kmp/                 the published KMP library
  src/commonMain         API, nodes, events, errors, capabilities
  src/nativeMain         cinterop implementation
  src/jvmMain            JNI implementation + NativeLoader
  src/wasmJsMain         HTMLMediaElement implementation + JS/TypeScript exports
  src/nativeInterop      mpv.def (system libraries only; libmpv.a is embedded)
jni/                     JNI bridge (C++), CMake, Android AAR, per-host modules
examples/mpv_cli         JVM command-line player
examples/player          SDL3 + Dear ImGui player (JVM/native/Android) + wasmJs browser
examples/player/android  Android JVM player APK
examples/player/android-native  Android native player APK (libmain.so)
```

## Static libmpv compilation

No runtime library packaging or extraction is involved. `native/build_mpv.py`
builds the complete stack from pinned tarballs and merges every archive into a
single self-contained `libmpv.a` per target:

- mpv 0.42.0 from the pinned submodule;
- FFmpeg 9.0.2 (static, built-in codecs/containers/formats, no external codec
  libraries);
- libplacebo 7.387.0, libass 0.17.5, FreeType 2.15.0, FriBidi 1.0.18 and
  HarfBuzz 15.1.0;
- Fontconfig 2.15.0 + Expat 2.7.3 on Linux/Android, ALSA 1.2.14 on Linux;
- CoreAudio on macOS, WASAPI on Windows, AudioTrack/OpenSL ES on Android.

The Gradle tasks `prepareMpvStaticSources` and `buildStaticMpv_<target>` drive
the script. Sources are verified by SHA-256 and cached under
`build/static-mpv/cache`; build trees and merged archives live under
`build/static-mpv/`. Nothing is downloaded at application runtime.

- **Kotlin/Native:** the merged archive is embedded directly in the cinterop
  klib (`-libraryPath` + `-staticLibrary libmpv.a`) and then into the final
  executable or shared library, just like sdl-kmp/ffmpeg-kmp. `mpv.def` only
  carries platform system libraries/frameworks. The published klib is built on
  a runner that can produce its static `libmpv.a` (natively or cross-compiled),
  so there is no `-lmpv` or runtime rpath.
- **JVM/Android JNI:** the merged archive is linked into the single
  `libmpv_jni` dynamic library (`jni/CMakeLists.txt`); the bridge calls
  `mpv_*` symbols directly. `NativeLoader` extracts only that one shared
  library from the classifier/AAR and loads it. No `libmpv.so`/`.dylib`/`.dll`
  or dependency libraries are shipped or searched at runtime.
- Linux static archives include compatibility shims in `native/linux_compat.c`
  for K/N's older glibc sysroot (C23 `__isoc23_*`, `getentropy`,
  `arc4random*`, `__libc_single_threaded`, `fcntl64`, float128 entry points).
  Keep them weak so multiple klibs can link into one executable. Linux embeds
  `libstdc++_runtime.a` (and ARM64 also `libgcc_runtime.a`); MinGW embeds only
  the `libstdc++` floating-point `to_chars`/`from_chars` objects
  (`floating_from_chars.o`, `floating_to_chars.o`; a full newer `libstdc++`
  overrides Kotlin/Native's older C++ runtime and makes its GC spin), plus
  `libgcc_eh_runtime.a`, `libgcc_runtime.a`, `libmingw_compat_runtime.a`
  (Win32 implementations of modern MinGW `clock_gettime64`/`nanosleep64`/
  `fstat64` in `native/mingw_compat.c`), and shcore/pathcch import libraries.
  Windows dependencies are compiled with `-D__USE_MINGW_ANSI_STDIO=1` so
  MinGW's C99 stdio wrappers are used instead of msvcrt's truncating
  `vsnprintf`; K/N's older `libmingwex` provides those wrappers.

The static configuration intentionally disables optional features that would
add large external dependency trees or GPU driver surfaces (Vulkan/OpenGL/
D3D11 GPU renderers, libplacebo shader compilers, libcurl/TLS, scripting,
optical discs, and external codec libraries). Software decoding, audio output,
subtitles (CoreText/DirectWrite/Fontconfig), the software render API, and the
full client API/event system are available.

mpv is built with `-Dgpl=false` and FFmpeg without `--enable-gpl`, producing
the LGPL-2.1-or-later configuration. Keep GPL-only mpv options disabled (for
example `cdda`, `dvbin`, `dvda`, `dvdnav`, `x11`, `direct3d`, `caca`,
`jack`, `oss-audio`) when changing `mpv_options`.

## Build requirements

On `PATH`: `meson`, `ninja`, `pkg-config`, `make`, `python3` (the script
bootstraps a local `jinja2` venv if missing), `gperf`, `cmake`, and a host
C/C++ toolchain. Android builds use the NDK from `ANDROID_NDK_HOME`,
`ANDROID_NDK_ROOT`, or the SDK's `ndk/` directory. Cross targets need their
cross compiler (`aarch64-linux-gnu-*`, `x86_64-w64-mingw32-*`).

## Build and test

```bash
# host JVM: self-contained JNI library; loads a generated WAV and plays it to EOF
./gradlew :mpv-kmp:jvmTest

# host native (macOS example; Linux/Windows use the matching target)
./gradlew :mpv-kmp:macosArm64Test

# build a merged static libmpv.a directly for one target
./gradlew buildStaticMpv_macosArm64

# compile bindings for every configured target; matching toolchains also build
# the embedded static libmpv.a
./gradlew :mpv-kmp:compileKotlinMacosX64 :mpv-kmp:compileKotlinLinuxX64 \
  :mpv-kmp:compileKotlinLinuxArm64 :mpv-kmp:compileKotlinMingwX64 \
  :mpv-kmp:compileKotlinAndroidNativeArm64 \
  :mpv-kmp:compileKotlinAndroidNativeArm32 \
  :mpv-kmp:compileKotlinAndroidNativeX64 \
  :mpv-kmp:compileKotlinAndroidNativeX86

# Android AAR (four ABIs)
./gradlew :android-jvm:assembleRelease

# examples
./gradlew :examples:mpv_cli:run --args="/path/to/video.mp4"

# complete desktop player (SDL3 + Dear ImGui; bundled sample.webm by default)
./gradlew :examples:player:jvmRun
SDL_VIDEO_DRIVER=dummy ./gradlew :examples:player:jvmRun --args="--no-audio --frames 300"

# native desktop player (macOS/Linux/Windows; libmpv is linked statically)
./gradlew :examples:player:linkDebugExecutableMacosArm64
SDL_VIDEO_DRIVER=dummy MPV_KMP_FRAMES=120 MPV_KMP_NO_AUDIO=1 \
  MPV_KMP_FILE="$PWD/examples/player/src/commonMain/resources/sample.webm" \
  ./examples/player/build/bin/macosArm64/debugExecutable/player.kexe

# Android JVM APK (AAR contains one static-linked libmpv_jni.so per ABI)
./gradlew :examples:player:android:assembleDebug

# Android native APK (libmpv is embedded statically in libmain.so)
./gradlew :examples:player:android-native:assembleDebug

# browser player
./gradlew :examples:player:copyWebAssets
python3 -m http.server -d examples/player/build/browserApp 8080

# Kotlin/Wasm npm package for the library (staged in mpv-kmp/build/npm)
./gradlew :mpv-kmp:assembleWasmNpm
```

The desktop player uses `cn.enaium.imgui:imgui-kmp:1.0.17-fixed.1.93.0` and
`cn.enaium.sdl:sdl-kmp:1.0.14-fixed.3.4.18` for its SDL/ImGui surface. It
provides a media path/URL input, load, play/pause, stop, mute, volume, a seek
bar with position and duration, fullscreen, and keyboard shortcuts (space,
arrows). The same player class runs on JVM, Kotlin/Native desktop, Android JVM
and Android native (SDLActivity loads `libmain.so` and calls the exported
`SDL_main`). The browser target has the same controls on top of the `MPVWeb`
backend. Android activities lock landscape, hide system bars, and scale ImGui
by display density; Play at EOF seeks to the start and resumes. Android native
APKs keep `libc++_shared.so` packaged for the K/N main shared library.

`jvmTest` verifies the full JNI path: player creation, initialization,
properties, observation and playback of a generated WAV to `EndFile(EOF)`
using the self-contained JNI library. `macosArm64Test` verifies the cinterop
path (creation, properties, property events) using the statically built
`libmpv.a` embedded in the klib.

## Publishing

`.github/workflows/publish.yml` publishes every artifact from a runner that
can build its static libmpv.a. Maven Central coordinates are immutable, so
each artifact is produced by exactly one runner:

- `macos-15` -> `mpv-kmp` metadata + JVM + `macosArm64` klib and
  `mpv-kmp-jni-jvm-darwin-aarch64`;
- `macos-15-intel` -> `macosX64` klib and `mpv-kmp-jni-jvm-darwin-x86_64`;
- `ubuntu-latest` -> `linuxX64`/`linuxArm64`/`mingwX64` klibs,
  `mpv-kmp-jni-jvm-linux-x86_64` and `mpv-kmp-jni-jvm-windows-x86_64`;
- `ubuntu-24.04-arm` -> `mpv-kmp-jni-jvm-linux-aarch64`;
- `ubuntu-latest` -> Android native klibs, `mpv-kmp-android-jvm` AAR and
  Android JVM artifacts;
- `ubuntu-latest` -> `wasmJs` klib.

The metadata module redirects to per-target klib modules, so all klibs must be
published together. Required repository secrets: `MAVEN_CENTRAL_USERNAME`,
`MAVEN_CENTRAL_PASSWORD`, `SIGNING_KEY`, `SIGNING_KEY_ID`,
`SIGNING_PASSWORD`.

`.github/workflows/test.yml` publishes artifacts to Maven Local, runs
JVM/native tests and the headless desktop player; it is triggered with
`gh workflow run test.yml --ref main`. `.github/workflows/publish.yml` is
triggered the same way and publishes the current version to Maven Central.
Because Maven Central coordinates are immutable, the publish workflow accepts
`-f target=macos-arm` or `-f target=macos-intel` (or `-f target=macos`) to
retry only unpublished macOS artifacts without resubmitting existing ones;
`target=all` (the default) publishes everything. The macOS jobs install Meson
in a runner-local venv and build gperf from source instead of running Homebrew,
because the Intel macOS 15 image has no Sequoia bottle for `gperf`/`cmake`.

The npm package version is the project version verbatim
(`1.0.4-fixed.0.42.0`). `:mpv-kmp:publishWasmNpm` publishes it locally; provide
the token with `-Pnpm.publish.key=<token>`, `npm.publish.key` in
`~/.gradle/gradle.properties`, or `NODE_AUTH_TOKEN`. Use
`-Pnpm.provenance=true` from CI and `-Pnpm.publish.dryRun=true` to validate the
tarball without uploading. WASM staging includes the compiled `.mjs`, `.wasm`,
TypeScript declarations, `LICENSE`, and a generated npm README in
`mpv-kmp/build/npm`; examples are not published to npm.

## Constraints and verification notes

- Do not introduce runtime loading or packaging of `libmpv.so`/`.dylib`/`.dll`;
  native/JNI artifacts must remain self-contained.
- Keep `mpv.def` limited to platform system libraries; static archives are
  embedded via cinterop.
- Android JNI/JNI AAR builds use 16 KiB page alignment (`max-page-size` and
  `common-page-size` 16384) and target all four ABIs.
- K/N does not support `linux-aarch64` as a host; cross-link `linuxArm64` on
  Linux x64 and skip native tests on the ARM runner.
- On this repository's CI, `macos-15-intel` Homebrew may spend a long time
  installing build tools from source; do not block non-macOS verification on
  it. Local macOS publishing covers the macOS artifacts when the runner is
  unavailable.
- Editing `native/build_mpv.py` changes a Gradle task input; cached source
  builds still need a clean rebuild only when the script's build commands
  change.
