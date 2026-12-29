@file:Suppress("DEPRECATION")

import cn.enaium.mpv.build.MpvStatic
import org.jetbrains.kotlin.gradle.ExperimentalWasmDsl
import org.jetbrains.kotlin.gradle.dsl.JvmTarget
import org.jetbrains.kotlin.gradle.plugin.mpp.KotlinNativeTarget

@OptIn(ExperimentalWasmDsl::class)

plugins {
    alias(libs.plugins.kotlin.multiplatform)
    alias(libs.plugins.android.kmp.library)
    alias(libs.plugins.maven.publish)
}

group = rootProject.group
version = rootProject.version

// Headers are taken from the pinned mpv submodule in mpv/ (v0.42.0,
// b0841e8c4d156b8403dc1876c4cbd9011eb583f3). Every buildable target gets a
// merged static libmpv.a (mpv + FFmpeg + libass + libplacebo and their static
// dependencies) embedded directly into its cinterop klib; see native/build_mpv.py.
val mpvHeaders = rootProject.file("mpv/include")

kotlin {
    // ==================== JVM ====================
    jvm {
        compilerOptions {
            jvmTarget.set(JvmTarget.JVM_21)
        }
        testRuns["test"].executionTask.configure {
            useJUnitPlatform()
        }
    }

    // ==================== Android (JVM) ====================
    // Android shares the JVM JNI implementation. The :android-jvm artifact
    // packages the per-ABI libmpv_jni.so into jniLibs.
    android {
        namespace = "cn.enaium.mpv"
        compileSdk = 36
        minSdk = 24

        compilations.configureEach {
            compileTaskProvider.configure {
                compilerOptions {
                    jvmTarget.set(JvmTarget.JVM_21)
                }
            }
        }
    }

    // ==================== Kotlin/Native ====================
    macosArm64()
    macosX64()

    linuxX64()
    linuxArm64()

    mingwX64()

    androidNativeArm64()
    androidNativeArm32()
    androidNativeX64()
    androidNativeX86()

    // ==================== Web (Wasm) ====================
    // The browser backend is implemented against HTMLMediaElement; there is
    // no libmpv binary for wasm.
    wasmJs {
        browser()
        binaries.executable()
        generateTypeScriptDefinitions()
    }

    // ==================== cinterop for every native target ====================
    // Like sdl-kmp/ffmpeg-kmp, the merged static libmpv.a is embedded in the
    // produced klib through cinterop's -staticLibrary option. Targets that
    // cannot be built on this host still produce header bindings while
    // publishing; CI builds each target on its matching runner.
    targets.withType<KotlinNativeTarget>().configureEach {
        val targetName = name
        val canBuild = MpvStatic.isBuildable(rootProject, targetName)
        val embeddedLibraries = buildList {
            add("libmpv.a")
            // HarfBuzz and libplacebo use C++. Linux embeds the matching GNU
            // libstdc++ runtime; MinGW embeds only libstdc++'s floating-point
            // charconv objects so it does not override Kotlin/Native's older
            // libstdc++ and break its GC.
            if (targetName.startsWith("linux") || targetName.startsWith("mingw")) {
                add("libstdc++_runtime.a")
            }
            if (targetName == "linuxArm64") {
                add("libgcc_runtime.a")
            }
            if (targetName.startsWith("mingw")) {
                add("libgcc_eh_runtime.a")
                add("libgcc_runtime.a")
                add("libmingw_compat_runtime.a")
                add("libshcore_runtime.a")
                add("libpathcch_runtime.a")
            }
        }
        compilations.getByName("main") {
            cinterops.create("mpv") {
                defFile(project.file("src/nativeInterop/cinterop/mpv.def"))
                includeDirs(mpvHeaders, project.file("src/nativeInterop/cinterop"))
                if (canBuild) {
                    val dir = MpvStatic.archiveDir(rootProject, targetName)
                    extraOpts(
                        listOf("-libraryPath", dir.absolutePath) +
                            embeddedLibraries.flatMap { listOf("-staticLibrary", it) },
                    )
                }
            }
            defaultSourceSet.kotlin.srcDir("src/nativeMain/kotlin")
        }
        if (canBuild) {
            val dir = MpvStatic.archiveDir(rootProject, targetName)
            tasks.matching {
                it.name.startsWith("cinterop") &&
                    it.name.lowercase().contains("mpv") &&
                    it.name.endsWith(targetName.replaceFirstChar { c -> c.uppercase() })
            }.configureEach {
                dependsOn(rootProject.tasks.named(MpvStatic.taskName(targetName)))
                embeddedLibraries.forEach { name ->
                    inputs.file(File(dir, name))
                }
            }
        }
    }

    // ==================== Source sets ====================
    sourceSets {
        commonMain {
            dependencies {
                api(libs.kotlinx.coroutines.core)
            }
        }

        commonTest {
            dependencies {
                implementation(libs.kotlin.test)
            }
        }

        jvmMain {
            dependencies {
                // Every desktop classifier is one self-contained JNI dynamic
                // library (libmpv and its dependencies are linked in
                // statically); NativeLoader picks the host one.
                runtimeOnly(project(":jni-jvm-linux-x86_64"))
                runtimeOnly(project(":jni-jvm-linux-aarch64"))
                runtimeOnly(project(":jni-jvm-darwin-x86_64"))
                runtimeOnly(project(":jni-jvm-darwin-aarch64"))
                runtimeOnly(project(":jni-jvm-windows-x86_64"))
            }
        }

        jvmTest {
            dependencies {
                implementation(libs.junit.jupiter)
                runtimeOnly(libs.junit.platform.launcher)
            }
        }

        getByName("androidMain") {
            // Android runs the same JVM JNI code; System.loadLibrary finds
            // the self-contained libmpv_jni.so in the APK's jniLibs
            // (packaged by :android-jvm).
            kotlin.srcDir("src/jvmMain/kotlin")
            dependencies {
                api(project(":android-jvm"))
            }
        }

        wasmJsMain {
            dependsOn(getByName("commonMain"))
            dependencies {
                implementation(libs.kotlinx.browser)
            }
        }
    }

}

// ==================== Publishing ====================
mavenPublishing {
    publishToMavenCentral(automaticRelease = true)
    signAllPublications()

    coordinates(
        groupId = group.toString(),
        artifactId = "mpv-kmp",
        version = null,
    )

    pom {
        name.set("mpv-kmp")
        description.set(
            "Kotlin Multiplatform bindings for libmpv 0.42.0. " +
                "Native klibs embed statically built libmpv together with FFmpeg, libass and " +
                "libplacebo; desktop JVM artifacts and the four-ABI Android AAR each ship one " +
                "self-contained JNI shared library linked from the same static archive; " +
                "wasmJs provides an HTMLMediaElement-backed implementation of the same API.",
        )
        url.set("https://github.com/Enaium/mpv-kmp")
        inceptionYear.set("2026")

        licenses {
            license {
                name.set("LGPL-2.1-or-later")
                url.set("https://www.gnu.org/licenses/lgpl-2.1.html")
                distribution.set("repo")
            }
        }

        developers {
            developer {
                id.set("Enaium")
            }
        }

        scm {
            url.set("https://github.com/Enaium/mpv-kmp")
            connection.set("scm:git:git@github.com:Enaium/mpv-kmp.git")
            developerConnection.set("scm:git:git@github.com:Enaium/mpv-kmp.git")
        }

        issueManagement {
            system.set("GitHub")
            url.set("https://github.com/Enaium/mpv-kmp/issues")
        }
    }
}

// ==================== wasm: npm package ====================
// The library's wasmJs target produces a standalone Kotlin/Wasm module with
// @JsExport functions (MPV.web.kt). Publish that module as @enaium/mpv-kmp so
// browser apps can use the MPVWeb backend from JavaScript/TypeScript without
// adding the example player to the package.
val npmPackageVersion: String = project.version.toString().also { semver ->
    require(Regex("^\\d+\\.\\d+\\.\\d+(?:-[0-9A-Za-z.-]+)?$").matches(semver)) {
        "Project version '$semver' is not valid npm semver"
    }
}
val wasmExecutableDir = layout.buildDirectory.dir(
    "compileSync/wasmJs/main/productionExecutable/kotlin",
)
val wasmNpmDir = layout.buildDirectory.dir("npm").get().asFile

val assembleWasmNpm by tasks.registering {
    group = "build"
    description = "Stages the @enaium/mpv-kmp Kotlin/Wasm npm package in build/npm."
    dependsOn(
        "wasmJsProductionExecutableCompileSync",
        "wasmJsProductionExecutableValidateGeneratedByCompilerTypeScript",
    )
    inputs.dir(wasmExecutableDir)
    inputs.property("npmPackageVersion", npmPackageVersion)
    outputs.dir(wasmNpmDir)
    doLast {
        wasmNpmDir.deleteRecursively()
        wasmNpmDir.mkdirs()
        copy {
            from(wasmExecutableDir) {
                include("*.mjs", "*.wasm", "*.d.mts", "*.map")
            }
            into(wasmNpmDir)
        }
        rootProject.file("LICENSE").copyTo(wasmNpmDir.resolve("LICENSE"), overwrite = true)
        wasmNpmDir.resolve("package.json").writeText(
            """
            {
              "name": "@enaium/mpv-kmp",
              "version": "$npmPackageVersion",
              "description": "Kotlin/Wasm browser backend for the mpv-kmp MPVWeb API",
              "license": "LGPL-2.1-or-later",
              "author": "Enaium",
              "type": "module",
              "keywords": [
                "mpv",
                "libmpv",
                "kotlin",
                "wasm",
                "video",
                "browser"
              ],
              "exports": {
                ".": {
                  "types": "./mpv-kmp-mpv-kmp.d.mts",
                  "import": "./mpv-kmp-mpv-kmp.mjs"
                },
                "./package.json": "./package.json"
              },
              "files": [
                "mpv-kmp-mpv-kmp.mjs",
                "mpv-kmp-mpv-kmp.import-object.mjs",
                "mpv-kmp-mpv-kmp.js-builtins.mjs",
                "mpv-kmp-mpv-kmp.wasm",
                "mpv-kmp-mpv-kmp.wasm.map",
                "mpv-kmp-mpv-kmp.d.mts",
                "LICENSE",
                "README.md"
              ],
              "homepage": "https://github.com/Enaium/mpv-kmp",
              "repository": {
                "type": "git",
                "url": "git+https://github.com/Enaium/mpv-kmp.git"
              },
              "bugs": {
                "url": "https://github.com/Enaium/mpv-kmp/issues"
              },
              "publishConfig": {
                "access": "public",
                "registry": "https://registry.npmjs.org/"
              }
            }
            """.trimIndent() + "\n",
        )
        wasmNpmDir.resolve("README.md").writeText(
            """
            # @enaium/mpv-kmp

            Kotlin/Wasm browser backend for [mpv-kmp](https://github.com/Enaium/mpv-kmp).
            It implements the `MPVWeb` API on an `HTMLVideoElement`; it does not
            bundle libmpv or the example player.

            ```js
            import * as mpv from '@enaium/mpv-kmp'

            const video = document.querySelector('video')
            const player = mpv.createPlayerFor(video)
            mpv.initialize(player)
            mpv.command(player, 'loadfile "video.mp4"')
            mpv.setFlag(player, 'pause', false)
            ```

            `createPlayer()` creates and appends a `<video controls>` element.
            Player handles are opaque references; use the exported functions to
            control them. `getString`, `getNumber`, and `getFlag` read mpv-style
            properties such as `time-pos`, `duration`, `pause`, and `volume`.
            Call `close(player)` when finished.

            The package is a compiled Kotlin/Wasm module. Its generated
            TypeScript declarations are included as `mpv-kmp-mpv-kmp.d.mts`.
            """.trimIndent() + "\n",
        )
    }
}

val publishWasmNpm by tasks.registering(Exec::class) {
    group = "publishing"
    description = "Publishes @enaium/mpv-kmp to npm (token: npm.publish.key or NODE_AUTH_TOKEN)."
    dependsOn(assembleWasmNpm)
    workingDir = wasmNpmDir
    val npmKey = providers.gradleProperty("npm.publish.key")
    val npmTag = providers.gradleProperty("npm.publish.tag").orNull
        ?.takeIf { it.isNotBlank() } ?: "latest"
    val dryRun = providers.gradleProperty("npm.publish.dryRun").orNull?.toBoolean() == true
    doFirst {
        val key = npmKey.orNull?.takeIf { it.isNotBlank() }
            ?: System.getenv("NODE_AUTH_TOKEN")?.takeIf { it.isNotBlank() }
        if (!dryRun && key == null) {
            throw GradleException(
                "npm.publish.key is not set: add it to ~/.gradle/gradle.properties, " +
                    "pass -Pnpm.publish.key=<token>, or set NODE_AUTH_TOKEN",
            )
        }
        // NODE_AUTH_TOKEN is expanded by npm through the environment, so the
        // token never lands in package.json/tarball; .npmrc is on npm's
        // never-publish list anyway.
        val npmrc = wasmNpmDir.resolve(".npmrc")
        if (key != null) {
            environment("NODE_AUTH_TOKEN", key)
            npmrc.writeText(
                "//registry.npmjs.org/:_authToken=\${NODE_AUTH_TOKEN}\n",
            )
        } else {
            npmrc.delete()
        }
        val args = mutableListOf("npm", "publish", "--access", "public", "--tag", npmTag)
        if (providers.gradleProperty("npm.provenance").orNull?.toBoolean() == true) {
            args += "--provenance"
        }
        if (dryRun) {
            args += "--dry-run"
        }
        commandLine(args)
    }
}
