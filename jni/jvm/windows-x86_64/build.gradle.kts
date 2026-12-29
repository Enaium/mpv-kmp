/*
 * Per-OS/arch JNI artifact: ships libmpv_jni as a classpath resource at
 * /cn/enaium/mpv/native/<classifier>/ for NativeLoader.
 *
 * The module name encodes the classifier (jni-jvm-darwin-aarch64), so this
 * file is identical across the five per-host modules.
 */
import cn.enaium.mpv.build.MpvStatic
import org.gradle.internal.os.OperatingSystem

plugins {
    `java-library`
    alias(libs.plugins.maven.publish)
}

group = rootProject.group
version = rootProject.version

val classifier = project.name.removePrefix("jni-jvm-")
val jniOs = classifier.substringBefore('-')
val jniArch = classifier.substringAfter('-')
val staticTarget = MpvStatic.classifierTargets.getValue(classifier)
val staticArchive = MpvStatic.archiveFile(rootProject, staticTarget)

java {
    sourceCompatibility = JavaVersion.VERSION_21
    targetCompatibility = JavaVersion.VERSION_21
}

fun resolveCmakeExecutable(): String {
    val exeName = if (OperatingSystem.current().isWindows) "cmake.exe" else "cmake"
    System.getenv("PATH")?.split(File.pathSeparator).orEmpty().forEach { dir ->
        val candidate = File(dir, exeName)
        if (candidate.isFile && candidate.canExecute()) return candidate.absolutePath
    }
    listOf("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/opt/local/bin").forEach { dir ->
        val candidate = File(dir, exeName)
        if (candidate.isFile && candidate.canExecute()) return candidate.absolutePath
    }
    return exeName
}

val cmakeExecutable: String by lazy { resolveCmakeExecutable() }

val hostOs = OperatingSystem.current()
val hostArch = System.getProperty("os.arch").lowercase()
val windowsHost = hostOs.isWindows

fun hasExecutable(name: String): Boolean =
    System.getenv("PATH")?.split(File.pathSeparator).orEmpty()
        .map { File(it, name) }
        .any { it.isFile && it.canExecute() }

fun resolveTool(name: String): String =
    System.getenv("PATH")?.split(File.pathSeparator).orEmpty()
        .map { File(it, name) }
        .firstOrNull { it.isFile && it.canExecute() }
        ?.absolutePath
        ?: name

val msysRoot = System.getenv("MSYS2_ROOT")?.takeIf { it.isNotBlank() } ?: "C:/msys64"
fun windowsTool(name: String): String = listOf(
    File("C:/mingw64/bin/$name.exe"),
    File(msysRoot, "mingw64/bin/$name.exe"),
).firstOrNull { it.isFile }
    ?.absolutePath
    ?.replace('\\', '/')
    ?: resolveTool(name)

val msysGcc = windowsTool("gcc")
val msysGxx = windowsTool("g++")
val msysAr = windowsTool("ar")
val msysRanlib = windowsTool("ranlib")
val msysMake = listOf(
    File("C:/mingw64/bin/make.exe"),
    File(msysRoot, "mingw64/bin/mingw32-make.exe"),
).firstOrNull { it.isFile }?.absolutePath?.replace('\\', '/') ?: "make"
val msysPath = listOf(
    File("C:/mingw64/bin").absolutePath,
    File(msysRoot, "mingw64/bin").absolutePath,
    File(msysRoot, "usr/bin").absolutePath,
    System.getenv("PATH").orEmpty(),
).joinToString(File.pathSeparator)

// The Windows JNI artifact links the merged static libmpv.a built for
// mingwX64. It can be produced natively with MSYS2 MinGW or cross-built on
// Linux with the x86_64-w64-mingw32 toolchain.
val canBuildHere = jniArch == "x86_64" &&
    MpvStatic.isBuildable(rootProject, staticTarget) &&
    (windowsHost || (hostOs.isLinux && hasExecutable("x86_64-w64-mingw32-g++")))

val libFile = when (jniOs) {
    "windows" -> "mpv_jni.dll"
    "darwin" -> "libmpv_jni.dylib"
    else -> "libmpv_jni.so"
}

val resourceDir = "cn/enaium/mpv/native/$classifier"
val nativeOutputDir = layout.buildDirectory.dir("jni-native/$classifier")
val cmakeBuildDir = layout.buildDirectory.dir("cmake-jni/$classifier")

val configureJniLibrary by tasks.registering(Exec::class) {
    group = "build"
    description = "cmake-configures libmpv_jni for $classifier."
    onlyIf { canBuildHere }
    if (canBuildHere) dependsOn(rootProject.tasks.named(MpvStatic.taskName(staticTarget)))
    val outDir = nativeOutputDir.get().asFile
    val buildDir = cmakeBuildDir.get().asFile
    doFirst {
        outDir.mkdirs()
        buildDir.mkdirs()
    }
    workingDir = buildDir
    if (windowsHost) environment("PATH", msysPath)
    val javaHome = System.getProperty("java.home") ?: System.getenv("JAVA_HOME") ?: ""
    val platformInclude = if (windowsHost) {
        "$javaHome/include/win32"
    } else {
        // Cross-compiling from Linux: the host JDK has no win32/jni_md.h.
        rootProject.file("jni/include/win32").absolutePath
    }
    val toolchainFlags = if (windowsHost) {
        listOf(
            "-G", "MinGW Makefiles",
            "-DCMAKE_C_COMPILER=$msysGcc",
            "-DCMAKE_CXX_COMPILER=$msysGxx",
            "-DCMAKE_AR=$msysAr",
            "-DCMAKE_RANLIB=$msysRanlib",
            "-DCMAKE_MAKE_PROGRAM=$msysMake",
        )
    } else {
        listOf(
            "-DCMAKE_SYSTEM_NAME=Windows",
            "-DCMAKE_SYSTEM_PROCESSOR=x86_64",
            "-DCMAKE_C_COMPILER=${resolveTool("x86_64-w64-mingw32-gcc")}",
            "-DCMAKE_CXX_COMPILER=${resolveTool("x86_64-w64-mingw32-g++")}",
            "-DCMAKE_AR=${resolveTool("x86_64-w64-mingw32-ar")}",
            "-DCMAKE_RANLIB=${resolveTool("x86_64-w64-mingw32-ranlib")}",
        )
    }
    commandLine(
        listOf(
            cmakeExecutable,
            rootProject.file("jni").absolutePath,
            "-DCMAKE_BUILD_TYPE=Release",
            "-DMPV_SOURCE_DIR=${rootProject.file("mpv").absolutePath}",
            "-DMPV_STATIC_LIBRARY=${staticArchive.absolutePath}",
            "-DJNI_INCLUDE_DIR=$javaHome/include",
            "-DJNI_INCLUDE_DIR_PLATFORM=$platformInclude",
            "-DCMAKE_LIBRARY_OUTPUT_DIRECTORY=${outDir.absolutePath}",
            "-DCMAKE_RUNTIME_OUTPUT_DIRECTORY=${outDir.absolutePath}",
        ) + toolchainFlags,
    )
}

val buildJniLibrary by tasks.registering(Exec::class) {
    group = "build"
    description = "Builds $libFile for $classifier."
    onlyIf { canBuildHere }
    dependsOn(configureJniLibrary)
    workingDir = cmakeBuildDir.get().asFile
    if (windowsHost) environment("PATH", msysPath)
    commandLine(cmakeExecutable, "--build", ".", "--config", "Release")
    inputs.file(rootProject.file("jni/CMakeLists.txt"))
    inputs.file(rootProject.file("jni/mpv_jni.cpp"))
    inputs.dir(rootProject.file("mpv/include"))
    inputs.file(staticArchive)
    outputs.file(nativeOutputDir.map { it.file(libFile) })
}

tasks.named<Copy>("processResources") {
    dependsOn(buildJniLibrary)
    from(buildJniLibrary.map { it.outputs.files }) {
        include(libFile)
        into(resourceDir)
    }
}

mavenPublishing {
    publishToMavenCentral(automaticRelease = true)
    signAllPublications()
    coordinates(
        groupId = rootProject.group.toString(),
        artifactId = "mpv-kmp-jni-jvm-$classifier",
        version = rootProject.version.toString(),
    )
    pom {
        name.set("mpv-kmp-jni-jvm-$classifier")
        description.set(
            "Self-contained JNI shared library for mpv-kmp on $jniOs/$jniArch: " +
                "libmpv, FFmpeg, libass, libplacebo and their dependencies are linked " +
                "statically into libmpv_jni. Loaded automatically by NativeLoader.",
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
