# mpv-kmp player example

A complete player UI built with `mpv-kmp`, `sdl-kmp` and `imgui-kmp`.

## Desktop (JVM)

```bash
./gradlew :examples:player:jvmRun
./gradlew :examples:player:jvmRun --args="--file /path/to/movie.mp4"
SDL_VIDEO_DRIVER=dummy ./gradlew :examples:player:jvmRun --args="--no-audio --frames 300"
```

The window uses SDL3 and the Dear ImGui SDL renderer backend. libmpv is put in
`vo=libmpv` mode; `MPVRenderContext` asks libmpv's software renderer for RGB0
frames, which are uploaded to an SDL streaming texture and drawn with
`ImGui.image`. Controls: path/URL + Load, play/pause, stop, mute, volume,
seek bar, time display, fullscreen, and space/arrow shortcuts. With no
`--file`, the bundled `src/commonMain/resources/sample.webm` is extracted and
played.

`--no-audio` selects the null audio output (headless CI);
`--frames N` exits after N rendered frames.

## Desktop (Kotlin/Native)

Targets: `macosArm64`, `macosX64`, `linuxX64`, `linuxArm64`, `mingwX64`.

```bash
./gradlew :examples:player:linkDebugExecutableMacosArm64
SDL_VIDEO_DRIVER=dummy MPV_KMP_FRAMES=120 MPV_KMP_NO_AUDIO=1 \
  MPV_KMP_FILE="$PWD/examples/player/src/commonMain/resources/sample.webm" \
  ./examples/player/build/bin/macosArm64/debugExecutable/player.kexe
```

The same `PlayerApp` uses the native `MPVRenderContext` (software renderer),
SDL3 and Dear ImGui. mpv, FFmpeg, libass, libplacebo and their dependencies
are compiled statically and embedded in the `:mpv-kmp` klib
(`native/build_mpv.py` / `buildStaticMpv_<target>`), so the executable links
the archive directly; there is no `mpv-runtime/` directory or rpath to manage.

## Android JVM

```bash
./gradlew :examples:player:android:assembleDebug
```

`MainActivity` extends `SDLActivity`, loads `sdl_jni` and `mpv_jni`, copies the
bundled sample to `cacheDir`, and runs the shared `PlayerApp` on SDL's thread.
The activity is locked to landscape. The `:android-jvm` AAR contains one
self-contained `libmpv_jni.so` per ABI, with libmpv, FFmpeg, libass,
libplacebo and Fontconfig linked in statically; consuming APKs need no
`libmpv.so` or dependency `.so` files.

## Android native

```bash
./gradlew :examples:player:android-native:assembleDebug
```

The player module builds `libmain.so` for all four Android ABIs with an
exported `SDL_main`; the `:mpv-kmp` klib embeds the static `libmpv.a` for each
ABI, so libmpv and its dependencies are linked into `libmain.so` itself. The
app packages `libmain.so` plus SDL/ImGui; it does not depend on the JNI AAR.
The activity is locked to landscape. The activity copies `sample.webm` to
`filesDir` before SDL starts, and the native entry point opens that path.

Both Android players hide the status and navigation bars, scale the Dear ImGui
UI by the display density, and make the Play button seek to the beginning when
the current file has reached EOF. The JNI bridge and `libmain.so` are linked
with 16 KiB ELF page alignment.

## Browser (wasmJs)

```bash
./gradlew :examples:player:copyWebAssets
python3 -m http.server -d examples/player/build/browserApp 8080
```

The page has the same play/pause, stop, seek, volume and mute controls, using
`MPVWeb` (`HTMLMediaElement`) instead of libmpv. `sample.webm` is served next
to the page.

The browser example is a static build only; npm publication is handled by the
`:mpv-kmp` library module.
