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
val hostArm64 = hostArch.contains("aarch64") || hostArch.contains("arm64")

// The aarch64 artifact must also be produced on the x86_64 Linux runner used
// by CI; install gcc-aarch64-linux-gnu and cross-compile the bridge.
val linuxCrossCompiler: File? = if (
    jniOs == "linux" && jniArch == "aarch64" && hostOs.isLinux && !hostArm64
) {
    val exeName = "aarch64-linux-gnu-g++"
    val searchDirs = System.getenv("PATH")?.split(File.pathSeparator).orEmpty() +
        listOf("/usr/bin", "/usr/local/bin")
    searchDirs
        .map { File(it, exeName) }
        .firstOrNull { it.isFile && it.canExecute() }
} else {
    null
}

// Each artifact links the merged static libmpv.a built for its target into
// one self-contained JNI shared library. The Linux x86_64 runner cross-builds
// aarch64 with gcc-aarch64-linux-gnu.
val canBuildHere = when (jniOs) {
    "darwin" -> hostOs.isMacOsX
    "linux" -> hostOs.isLinux && MpvStatic.isBuildable(rootProject, staticTarget) && when (jniArch) {
        "x86_64" -> !hostArm64
        "aarch64" -> hostArm64 || linuxCrossCompiler != null
        else -> false
    }

    "windows" -> hostOs.isWindows && jniArch == "x86_64"
    else -> false
}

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
    val javaHome = System.getProperty("java.home") ?: System.getenv("JAVA_HOME") ?: ""
    val jniPlatform = when (jniOs) {
        "darwin" -> "darwin"
        "windows" -> "win32"
        else -> "linux"
    }
    val crossFlags = if (linuxCrossCompiler != null) {
        val binDir = linuxCrossCompiler.parentFile
        listOf(
            "-DCMAKE_SYSTEM_NAME=Linux",
            "-DCMAKE_SYSTEM_PROCESSOR=aarch64",
            "-DCMAKE_CXX_COMPILER=${linuxCrossCompiler.absolutePath}",
            "-DCMAKE_AR=${File(binDir, "aarch64-linux-gnu-ar").absolutePath}",
            "-DCMAKE_RANLIB=${File(binDir, "aarch64-linux-gnu-ranlib").absolutePath}",
        )
    } else {
        emptyList()
    }
    val archFlags = when {
        jniOs == "darwin" && jniArch == "aarch64" ->
            listOf("-DCMAKE_OSX_ARCHITECTURES=arm64", "-DCMAKE_SYSTEM_PROCESSOR=arm64")

        jniOs == "darwin" ->
            listOf("-DCMAKE_OSX_ARCHITECTURES=x86_64", "-DCMAKE_SYSTEM_PROCESSOR=x86_64")

        else -> emptyList()
    }
    commandLine(
        listOf(
            cmakeExecutable,
            rootProject.file("jni").absolutePath,
            "-DCMAKE_BUILD_TYPE=Release",
            "-DMPV_SOURCE_DIR=${rootProject.file("mpv").absolutePath}",
            "-DMPV_STATIC_LIBRARY=${staticArchive.absolutePath}",
            "-DJNI_INCLUDE_DIR=$javaHome/include",
            "-DJNI_INCLUDE_DIR_PLATFORM=$javaHome/include/$jniPlatform",
            "-DCMAKE_LIBRARY_OUTPUT_DIRECTORY=${outDir.absolutePath}",
        ) + crossFlags + archFlags +
            if (jniOs == "darwin") listOf("-DCMAKE_OSX_DEPLOYMENT_TARGET=12.0") else emptyList(),
    )
}

val buildJniLibrary by tasks.registering(Exec::class) {
    group = "build"
    description = "Builds $libFile for $classifier."
    onlyIf { canBuildHere }
    dependsOn(configureJniLibrary)
    workingDir = cmakeBuildDir.get().asFile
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
