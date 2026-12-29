# mpv-kmp

Kotlin Multiplatform bindings for [libmpv](https://github.com/mpv-player/mpv), pinned to **mpv 0.42.0** (`b0841e8c4d156b8403dc1876c4cbd9011eb583f3`).

Library version: **`1.0.4-fixed.0.42.0`** (`<kmp-version>-fixed.<libmpv-version>`).

The same Kotlin API works on JVM, Android, macOS, Linux, Windows and the web.
Native, JVM and Android artifacts bundle libmpv statically; no system libmpv
installation is required. The web target provides a browser-backed
implementation of the same API.

## Supported platforms

| Platform | Kotlin target | Notes |
|---|---|---|
| JVM | `jvm` | Linux x64/arm64, macOS x64/arm64, Windows x64 |
| Android | `android` | Four ABI-specific AARs, 16 KiB page-aligned |
| macOS | `macosArm64`, `macosX64` | Static libmpv embedded |
| Linux | `linuxX64`, `linuxArm64` | Static libmpv embedded |
| Windows | `mingwX64` | Static libmpv embedded |
| Android native | `androidNativeArm64`, `androidNativeArm32`, `androidNativeX64`, `androidNativeX86` | Static libmpv embedded, 16 KiB page-aligned |
| Web | `wasmJs` | `HTMLVideoElement` backend |

Not provided: Windows arm64, Linux arm32, iOS/tvOS.

## Artifacts

All artifacts are published to Maven Central under `cn.enaium.mpv`.

| Artifact | Description |
|---|---|
| `mpv-kmp` | Common API, native klibs and JVM/wasm variants |
| `mpv-kmp-jni-jvm-linux-x86_64` | Self-contained `libmpv_jni.so` |
| `mpv-kmp-jni-jvm-linux-aarch64` | Self-contained `libmpv_jni.so` |
| `mpv-kmp-jni-jvm-darwin-x86_64` | Self-contained `libmpv_jni.dylib` |
| `mpv-kmp-jni-jvm-darwin-aarch64` | Self-contained `libmpv_jni.dylib` |
| `mpv-kmp-jni-jvm-windows-x86_64` | Self-contained `mpv_jni.dll` |
| `mpv-kmp-android-jvm` | AAR with four self-contained `libmpv_jni.so` ABIs |

The JavaScript/TypeScript package is published to npm as `@enaium/mpv-kmp`.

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
reads, log messages and the full event set. `MPVNode` is an immutable copy of
`mpv_node` (`Text`, `Flag`, `Int64`, `DoubleValue`, `ArrayValue`, `MapValue`,
`BytesValue`), so no native pointer escapes the binding.

### Software renderer

JVM, Android and Kotlin/Native expose libmpv's software renderer for embedding
video in a host UI:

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
cinterop for applications that own an OpenGL/Metal/Vulkan/D3D11 context.

### Capabilities

Every client reports what the backend actually does:

```kotlin
player.capabilities.platform                     // "jvm" | "android" | "native" | "wasmJs"
player.capabilities.support(MPVFeature.SHADERS) // SUPPORTED | PARTIAL | EMULATED | UNSUPPORTED
```

Desktop and Android support the client API, property observation, async
commands, software video output, audio output, subtitles and the software
render API. Hardware decoding, GPU renderers, scripting and external codec
libraries are disabled; HTTP works, TLS network streams are partial. In the
browser, playback and basic controls are supported or emulated, while render
APIs, shaders, scripting and custom protocols are unsupported.

## Web backend

`wasmJs` cannot run libmpv; `MPVWeb` implements the same `MPVClient` interface
on `HTMLVideoElement`:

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
`<body>`. Unsupported mpv properties/commands throw `MPVException` with
`MPV_ERROR_PROPERTY_NOT_FOUND` or `MPV_ERROR_UNSUPPORTED`.

The npm package exposes `createPlayer`, `createPlayerFor`, `initialize`,
`command`, `getString`/`getNumber`/`getFlag`, the corresponding setters, and
`close`:

```js
import * as mpv from '@enaium/mpv-kmp'

const video = document.querySelector('video')
const player = mpv.createPlayerFor(video)
mpv.initialize(player)
mpv.command(player, 'loadfile "video.mp4"')
mpv.setFlag(player, 'pause', false)
```

`createPlayer()` creates and appends a `<video controls>` element. TypeScript
declarations are included.

## Limitations

- The web backend is limited to what `HTMLMediaElement` exposes.
- No Windows arm64, Linux arm32, iOS or tvOS targets.
- High-level GPU render contexts are not provided; only the CPU software
  renderer and low-level Kotlin/Native headers are included.
- The static build omits TLS network streams, scripting and external codec
  libraries.

## License

**LGPL-2.1-or-later**; see `LICENSE`. libmpv and FFmpeg are built in their
LGPL 2.1+ configurations with GPL-only components disabled. The mpv submodule
retains its own GPL-2.0-or-later/LGPL-2.1-or-later licensing.
