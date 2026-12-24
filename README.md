# mpv-kmp

Kotlin Multiplatform bindings for [libmpv](https://github.com/mpv-player/mpv), pinned to **mpv 0.42.0** (`b0841e8c4d156b8403dc1876c4cbd9011eb583f3`).

Library version: **`1.0.1-fixed.0.42.0`** (`<kmp-version>-fixed.<libmpv-version>`).

The client API (`mpv/client.h`, API version 2.6) is exposed through one common
Kotlin API on JVM, Android, macOS, Linux, Windows, the four Android NDKs and
`wasmJs`. The native/JVM backends call real libmpv; the browser backend is an
`HTMLMediaElement` implementation of the same contract, with its limits
reported through `MPVClient.capabilities`.

## Supported platforms

| Platform | KMP target | Backend |
|---|---|---|
| JVM (macOS/Linux/Windows) | `jvm` | one self-contained `libmpv_jni` shared library linked from static `libmpv.a` |
| Android (JVM) | `android` | one self-contained `libmpv_jni.so` per ABI in an AAR; four ABIs (`arm64-v8a`, `armeabi-v7a`, `x86_64`, `x86`), 16 KiB page-aligned |
| macOS | `macosArm64`, `macosX64` | cinterop with static `libmpv.a` embedded in the klib |
| Linux | `linuxX64`, `linuxArm64` | cinterop with static `libmpv.a` embedded in the klib |
| Windows | `mingwX64` | cinterop with static `libmpv.a` embedded in the klib |
| Android native | `androidNativeArm64`, `androidNativeArm32`, `androidNativeX64`, `androidNativeX86` | cinterop with static `libmpv.a` embedded in the klib, 16 KiB page-aligned |
| Web | `wasmJs` | `HTMLVideoElement` backend, no libmpv |

Not provided: Windows arm64 and Linux arm32 (no Kotlin/Native targets), and
iOS/tvOS (outside this binding's scope). The JVM artifacts cover
`linux-x86_64`, `linux-aarch64`, `darwin-x86_64`, `darwin-aarch64` and
`windows-x86_64`.

## Static libmpv compilation

No runtime library packaging or extraction is involved. `native/build_mpv.py`
builds the complete stack from pinned tarballs and merges every archive into a
single self-contained `libmpv.a` for each target:

- mpv 0.42.0 from the pinned submodule;
- FFmpeg 9.0.2 (static, built-in codecs/containers/formats, no external codec
  libraries);
- libplacebo 7.387.0, libass 0.17.5, FreeType 2.15.0, FriBidi 1.0.18 and
  HarfBuzz 15.1.0;
- Fontconfig 2.17.1 + Expat 2.7.3 on Linux/Android, ALSA 1.2.14 on Linux;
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

Build requirements on `PATH`: `meson`, `ninja`, `pkg-config`, `make`,
`python3` (the script bootstraps a local `jinja2` venv if missing), `gperf`,
`cmake`, and a host C/C++ toolchain. Android builds use the NDK from
`ANDROID_NDK_HOME`, `ANDROID_NDK_ROOT`, or the SDK's `ndk/` directory. Cross
targets need their cross compiler (`aarch64-linux-gnu-*`,
`x86_64-w64-mingw32-*`).

The static configuration intentionally disables optional features that would
add large external dependency trees or GPU driver surfaces (Vulkan/OpenGL/
D3D11 GPU renderers, libplacebo shader compilers, libcurl/TLS, scripting,
optical discs, and external codec libraries). Software decoding, audio output,
subtitles (CoreText/DirectWrite/Fontconfig), the software render API, and the
full client API/event system are available.

## Usage

```kotlin
import cn.enaium.mpv.*
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.takeWhile
import kotlinx.coroutines.launch

fun main() = kotlinx.coroutines.runBlocking {
    MPV.create {
        setOption("vo", "libmpv")
    }.use { player ->
        player.initialize()
        val events = launch(start = kotlinx.coroutines.CoroutineStart.UNDISPATCHED) {
            player.events
                .takeWhile { it !is MPVEvent.EndFile }
                .collect { event ->
                    when (event) {
                        is MPVEvent.FileLoaded ->
                            println("duration: ${player.getPropertyDouble(MPVProperty.DURATION)}")

                        is MPVEvent.PropertyChange ->
                            println("${event.name} = ${event.value}")

                        else -> Unit
                    }
                }
            println("playback ended")
        }
        // Subscribe before loading: events are not replayed.
        try {
            player.observeProperty(MPVProperty.TIME_POS, 1L, MPVFormat.DOUBLE)
            player.command("loadfile", "video.mp4")
            events.join()
        } finally {
            events.cancel()
        }
    }
}
```

The API mirrors libmpv's synchronous client API: options before
`initialize()`, commands, properties in `STRING`/`FLAG`/`INT64`/`DOUBLE`/`NODE`
formats, property observation, synchronous and asynchronous commands/property
reads, log messages and the full event set. `MPVNode` is an immutable copy of `mpv_node`
(`Text`, `Flag`, `Int64`, `DoubleValue`, `ArrayValue`, `MapValue`,
`BytesValue`), so no native pointer escapes the binding.

The JVM, Android and Kotlin/Native backends expose libmpv's software renderer
for embedding video in a host UI (the desktop player uploads each frame to an
SDL texture):

```kotlin
val player = MPV.create { setOption("vo", "libmpv") }
player.initialize()
val render = player.createRenderContext(1280, 720)
render.use {
    player.command("loadfile", "video.webm")
    if (render.update()) {
        val frame = render.render() // width, height, stride, RGB0 pixels
        uploadToTexture(frame!!.pixels, frame.stride)
        render.reportSwap()
    }
}
```

`mpv/render.h` and `mpv/render_gl.h` are also bound for Kotlin/Native through
cinterop, so native applications can build OpenGL/Metal-style renderers with
the low-level API. The OpenGL/Metal/Vulkan/D3D11 high-level backends are still
application-owned; this revision provides the CPU software target on all
libmpv backends.

Every client reports what the backend really does:

```kotlin
player.capabilities.platform                 // "jvm" | "android" | "native" | "wasmJs"
player.capabilities.support(MPVFeature.SHADERS) // SUPPORTED | PARTIAL | EMULATED | UNSUPPORTED
```

On desktop/Android the client API, property observation, async commands,
software video output, audio output, subtitles and the software render API are
`SUPPORTED`. The static build disables hardware decoding, GPU shaders/scripting
and external codec libraries, and supports HTTP but not TLS network streams
(`NETWORK_STREAMS` is `PARTIAL`). In the browser, `loadfile`/playback/volume/
properties are supported or partially supported, while the render API, shaders,
scripting and custom protocols are `UNSUPPORTED`.

## Web backend

`wasmJs` cannot run libmpv: WebAssembly has no native FFmpeg/audio/video
surface, and browser security policy owns media access. `MPVWeb` implements the
same `MPVClient` interface on `HTMLVideoElement`:

```kotlin
import cn.enaium.mpv.MPVWeb
import kotlinx.browser.document
import org.w3c.dom.HTMLVideoElement
import kotlin.js.unsafeCast

val video = document.getElementById("player")!!.unsafeCast<HTMLVideoElement>()
val player = MPVWeb.create(video)
player.initialize()
player.command("loadfile", "https://example.com/video.mp4")
```

`MPV.create()` also works in the browser and creates a `<video controls>` in
`<body>`. Browser decoding, container and protocol support are the browser's;
mpv-only properties/commands throw `MPVException` with
`MPV_ERROR_PROPERTY_NOT_FOUND`/`MPV_ERROR_UNSUPPORTED`. Property changes are
derived from media events and the `timeupdate` tick, and async replies are
emitted immediately (reported as `EMULATED`).

The wasmJs target also builds a standalone JavaScript/TypeScript module. It is
published as `@enaium/mpv-kmp` and exposes `createPlayer`, `createPlayerFor`,
`initialize`, `command`, `getString`/`getNumber`/`getFlag`, the corresponding
setters, and `close`:

```js
import * as mpv from '@enaium/mpv-kmp'

const video = document.querySelector('video')
const player = mpv.createPlayerFor(video)
mpv.initialize(player)
mpv.command(player, 'loadfile "video.mp4"')
mpv.setFlag(player, 'pause', false)
```

`createPlayer()` creates and appends a `<video controls>` element. The player
handle is an opaque reference; use the exported functions to access it. The
generated TypeScript declarations ship with the package.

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

## Build and test

```bash
# host JVM: self-contained JNI library; loads a generated WAV and plays it to EOF
./gradlew :mpv-kmp:jvmTest

# host native (macOS example; Linux/Windows use the matching target)
# The klib embeds the statically built libmpv.a.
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
`cn.enaium.sdl:sdl-kmp:1.0.14-fixed.3.4.18` for its SDL/ImGui surface. It provides a media
path/URL input, load, play/pause, stop, mute, volume, a seek bar with position
and duration, fullscreen, and keyboard shortcuts (space, arrows). The same
player class runs on JVM, Kotlin/Native desktop, Android JVM and Android native
(SDLActivity loads `libmain.so` and calls the exported `SDL_main`). The browser
target has the same controls on top of the `MPVWeb` backend. The Android
activities lock landscape, hide system bars, and scale ImGui by display density;
Play at EOF seeks to the start and resumes.

`jvmTest` verifies the full JNI path: player creation, initialization,
properties, observation and playback of a generated WAV to `EndFile(EOF)`
using the self-contained JNI library. `macosArm64Test` verifies the cinterop
path (creation, properties, property events) using the statically built
`libmpv.a` embedded in the klib.

## Publishing

| Artifact | Contents |
|---|---|
| `cn.enaium.mpv:mpv-kmp:1.0.1-fixed.0.42.0` | common API, native klibs, JVM/wasm variants |
| `cn.enaium.mpv:mpv-kmp-jni-jvm-linux-x86_64` | self-contained `libmpv_jni.so` (static libmpv/FFmpeg/libass/libplacebo inside) |
| `cn.enaium.mpv:mpv-kmp-jni-jvm-linux-aarch64` | self-contained `libmpv_jni.so` (static libmpv/FFmpeg/libass/libplacebo inside) |
| `cn.enaium.mpv:mpv-kmp-jni-jvm-darwin-x86_64` | self-contained `libmpv_jni.dylib` (static libmpv/FFmpeg/libass/libplacebo inside) |
| `cn.enaium.mpv:mpv-kmp-jni-jvm-darwin-aarch64` | self-contained `libmpv_jni.dylib` (static libmpv/FFmpeg/libass/libplacebo inside) |
| `cn.enaium.mpv:mpv-kmp-jni-jvm-windows-x86_64` | self-contained `mpv_jni.dll` (static libmpv/FFmpeg/libass/libplacebo inside) |
| `cn.enaium.mpv:mpv-kmp-android-jvm` | AAR with four self-contained `libmpv_jni.so` ABIs |
| `@enaium/mpv-kmp` (npm) | compiled Kotlin/Wasm browser backend with JS/TypeScript exports |

Each JNI module links the static archive for its target (cross-compiling is
supported where the matching cross compiler/NDK is installed). Build every
artifact on a runner that can produce its static libmpv.a before publishing.
`.github/workflows/test.yml` publishes the artifacts to Maven Local, runs the
JVM/native tests and the desktop player headless. `.github/workflows/publish.yml`
publishes Maven Central coordinates from their matching runners. The npm
package is published locally with `:mpv-kmp:publishWasmNpm`.

The wasmJs target also builds a standalone Kotlin/Wasm executable with
`@JsExport` functions (`createPlayer`, `initialize`, `command`,
`getString`/`getNumber`/`getFlag`, and property setters). `:mpv-kmp:assembleWasmNpm`
stages the compiled `.mjs`, `.wasm`, TypeScript declarations, LICENSE, and a
generated npm README in `mpv-kmp/build/npm`; `:mpv-kmp:publishWasmNpm` uploads
it. Examples are not published to npm. The npm version is the project version
verbatim (`1.0.1-fixed.0.42.0`). Provide the token with
`-Pnpm.publish.key=<token>`, `npm.publish.key` in
`~/.gradle/gradle.properties`, or `NODE_AUTH_TOKEN`. Use
`-Pnpm.provenance=true` from CI and `-Pnpm.publish.dryRun=true` to validate the
tarball without uploading.

## Status and limits

- Client API: complete for the 0.42.0 surface used by the Kotlin API
  (commands, properties, observation, async replies, logs, events, nodes).
- Render API: the JVM/Android/Kotlin/Native backends implement libmpv's software renderer
  (`createRenderContext` / `MPVRenderContext`, RGB0/BGR0 frames). The desktop
  player uploads those frames to an SDL texture and draws them through Dear
  ImGui. `mpv/render.h` and `mpv/render_gl.h` are bound for Kotlin/Native
  through cinterop for applications that own an OpenGL/Metal/Vulkan/D3D11
  context; a high-level GPU render context is not provided by this revision.
- Web: no libmpv semantics beyond what `HTMLMediaElement` exposes.
- The JNI bridge links the pinned static libmpv directly into its one shared
  library; the client API version is reported through `MPV.clientApiVersion()`
  and the pinned headers guarantee the ABI used.

## License

The project is licensed under **GPL-2.0-or-later** (see `LICENSE`). The `mpv`
submodule retains its own GPL-2.0-or-later/LGPL-2.1-or-later licensing.
The static archives embedded in klibs and JNI artifacts link libmpv (GPL) with
FFmpeg (GPL build), libass (ISC), libplacebo (LGPL), FreeType, FriBidi,
HarfBuzz, Fontconfig, Expat and ALSA; redistributors must comply with those
projects' licenses. The upstream `LICENSE*` files are in their respective
sources under `mpv/` and downloaded dependency trees.
