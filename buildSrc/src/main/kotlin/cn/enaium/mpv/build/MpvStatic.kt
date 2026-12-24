package cn.enaium.mpv.build

import java.io.File
import java.nio.file.Files
import org.gradle.api.DefaultTask
import org.gradle.api.GradleException
import org.gradle.api.Project
import org.gradle.api.file.DirectoryProperty
import org.gradle.api.file.RegularFileProperty
import org.gradle.api.provider.Property
import org.gradle.api.tasks.Input
import org.gradle.api.tasks.InputFile
import org.gradle.api.tasks.OutputDirectory
import org.gradle.api.tasks.TaskAction
import org.gradle.internal.os.OperatingSystem

/**
 * Static libmpv build wiring shared by the root build, the Kotlin/Native
 * cinterop configuration, and the per-classifier JNI projects.
 *
 * `native/build_mpv.py` builds mpv, FFmpeg, libass, libplacebo and their
 * static dependencies for one Kotlin/Native target and merges every archive
 * into a single `libmpv.a`. The same archive is embedded in the klib through
 * cinterop and linked into the single `libmpv_jni` shared library.
 */
object MpvStatic {
    val targets: List<String> = listOf(
        "macosArm64",
        "macosX64",
        "linuxX64",
        "linuxArm64",
        "mingwX64",
        "androidNativeArm64",
        "androidNativeArm32",
        "androidNativeX64",
        "androidNativeX86",
    )

    /** jni-jvm-* classifier to Kotlin/Native target name. */
    val classifierTargets: Map<String, String> = mapOf(
        "darwin-aarch64" to "macosArm64",
        "darwin-x86_64" to "macosX64",
        "linux-x86_64" to "linuxX64",
        "linux-aarch64" to "linuxArm64",
        "windows-x86_64" to "mingwX64",
    )

    /** Android Kotlin/Native target name to ABI. */
    val androidAbiTargets: Map<String, String> = mapOf(
        "androidNativeArm64" to "arm64-v8a",
        "androidNativeArm32" to "armeabi-v7a",
        "androidNativeX64" to "x86_64",
        "androidNativeX86" to "x86",
    )

    fun taskName(target: String): String = "buildStaticMpv_$target"

    fun archiveDir(rootProject: Project, target: String): File =
        rootProject.layout.buildDirectory.dir("static-mpv/$target").get().asFile

    fun archiveFile(rootProject: Project, target: String): File =
        File(archiveDir(rootProject, target), "libmpv.a")

    fun sourcesDir(rootProject: Project): File =
        rootProject.layout.buildDirectory.dir("static-mpv/sources").get().asFile

    fun cacheDir(rootProject: Project): File =
        rootProject.layout.buildDirectory.dir("static-mpv/cache").get().asFile

    fun workDir(rootProject: Project, target: String): File =
        rootProject.layout.buildDirectory.dir("static-mpv/work/$target").get().asFile

    fun localSdkDir(rootProject: Project): String? {
        val file = rootProject.file("local.properties")
        if (!file.isFile) return null
        return file.readLines()
            .firstOrNull { it.trimStart().startsWith("sdk.dir=") }
            ?.substringAfter('=')
            ?.trim()
            ?.takeIf { it.isNotEmpty() }
    }

    fun androidNdkDir(rootProject: Project): File? {
        val envCandidates = listOf(
            System.getenv("ANDROID_NDK_HOME"),
            System.getenv("ANDROID_NDK_ROOT"),
            System.getenv("ANDROID_NDK"),
        )
        envCandidates.filterNotNull().filter { it.isNotBlank() }.forEach { value ->
            val dir = File(value)
            if (File(dir, "build/cmake/android.toolchain.cmake").isFile) return dir
        }
        val sdkCandidates = listOfNotNull(
            System.getenv("ANDROID_HOME"),
            System.getenv("ANDROID_SDK_ROOT"),
            localSdkDir(rootProject),
            "${System.getProperty("user.home")}/Library/Android/sdk",
            "${System.getProperty("user.home")}/Android/Sdk",
        )
        sdkCandidates.forEach { sdk ->
            val ndkParent = File(sdk, "ndk")
            if (!ndkParent.isDirectory) return@forEach
            val pinned = File(ndkParent, "27.0.12077973")
            if (pinned.isDirectory) return pinned
            val newest = ndkParent.listFiles()
                ?.filter { it.isDirectory && it.name.matches(Regex("\\d+\\.\\d+\\.\\d+.*")) }
                ?.maxByOrNull { it.name }
            if (newest != null) return newest
        }
        return null
    }

    private fun pathDirs(rootProject: Project): List<String> = buildList {
        if (OperatingSystem.current().isMacOsX) {
            add("/opt/homebrew/bin")
            add("/usr/local/bin")
            add("/opt/local/bin")
        }
        if (OperatingSystem.current().isWindows) {
            add("C:\\msys64\\mingw64\\bin")
            add("C:\\msys64\\usr\\bin")
        }
        addAll(System.getenv("PATH").orEmpty().split(File.pathSeparator).filter { it.isNotBlank() })
    }

    fun findExecutable(rootProject: Project, name: String): String? =
        pathDirs(rootProject).map { File(it, name) }.firstOrNull { it.isFile && it.canExecute() }?.absolutePath

    private fun hostArch(): String = System.getProperty("os.arch").orEmpty().lowercase().let {
        when {
            it.contains("aarch64") || it.contains("arm64") -> "aarch64"
            else -> "x86_64"
        }
    }

    fun isBuildable(rootProject: Project, target: String): Boolean {
        val os = OperatingSystem.current()
        val arch = hostArch()
        return when {
            target.startsWith("macos") -> os.isMacOsX
            target == "linuxX64" -> os.isLinux &&
                (arch == "x86_64" || findExecutable(rootProject, "x86_64-linux-gnu-gcc") != null)
            target == "linuxArm64" -> os.isLinux &&
                (arch == "aarch64" || findExecutable(rootProject, "aarch64-linux-gnu-gcc") != null)
            target == "mingwX64" -> when {
                os.isWindows -> findExecutable(rootProject, "gcc.exe") != null ||
                    findExecutable(rootProject, "gcc") != null
                else -> findExecutable(rootProject, "x86_64-w64-mingw32-gcc") != null
            }
            target.startsWith("androidNative") -> androidNdkDir(rootProject) != null
            else -> false
        }
    }

    fun pythonExecutable(rootProject: Project): String {
        val candidates = listOfNotNull(
            System.getenv("MPV_STATIC_PYTHON"),
            System.getenv("PYTHON"),
            findExecutable(rootProject, "python3"),
            findExecutable(rootProject, "python"),
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/usr/bin/python3",
        ).filter { it.isNotBlank() }
        for (candidate in candidates) {
            val file = File(candidate)
            if (file.isFile && file.canExecute()) return file.absolutePath
        }
        return "python3"
    }
}

/**
 * Runs `native/build_mpv.py` to build the merged static libmpv archive for
 * one Kotlin/Native target.
 */
abstract class BuildStaticMpvTask : DefaultTask() {
    @get:Input
    abstract val targetName: Property<String>

    @get:Input
    abstract val projectRoot: Property<String>

    @get:InputFile
    abstract val scriptFile: RegularFileProperty

    @get:Input
    abstract val cacheDir: Property<String>

    @get:Input
    abstract val sourcesDir: Property<String>

    @get:Input
    abstract val workDir: Property<String>

    @get:OutputDirectory
    abstract val outputDir: DirectoryProperty

    @TaskAction
    fun build() {
        val root = File(projectRoot.get())
        val outputDir = outputDir.get().asFile
        outputDir.mkdirs()
        val python = MpvStatic.pythonExecutable(project)
        val command = listOf(
            python,
            scriptFile.get().asFile.absolutePath,
            "--target", targetName.get(),
            "--output-dir", outputDir.absolutePath,
            "--work-dir", workDir.get(),
            "--cache-dir", cacheDir.get(),
            "--sources-dir", sourcesDir.get(),
        )
        val process = ProcessBuilder(command)
            .directory(root)
            .redirectErrorStream(true)
            .apply {
                environment()["PATH"] = buildPath(root)
            }
            .start()
        val lines = mutableListOf<String>()
        process.inputStream.bufferedReader().use { reader ->
            while (true) {
                val line = reader.readLine() ?: break
                logger.lifecycle(line)
                lines += line
            }
        }
        val exit = process.waitFor()
        if (exit != 0) {
            throw GradleException(
                "Static libmpv build failed for ${targetName.get()} (exit $exit). " +
                    "See ${workDir.get()}/logs or run:\n  ${command.joinToString(" ")}",
            )
        }
        val archive = File(outputDir, "libmpv.a")
        if (!archive.isFile) {
            throw GradleException(
                "Static libmpv build for ${targetName.get()} did not produce " +
                    archive.absolutePath,
            )
        }
    }

    private fun buildPath(root: File): String {
        val dirs = buildList {
            if (OperatingSystem.current().isMacOsX) {
                add("/opt/homebrew/bin")
                add("/usr/local/bin")
            }
            if (OperatingSystem.current().isWindows) {
                add("C:\\msys64\\mingw64\\bin")
                add("C:\\msys64\\usr\\bin")
            }
            addAll(System.getenv("PATH").orEmpty().split(File.pathSeparator).filter { it.isNotBlank() })
        }.distinct()
        return dirs.joinToString(File.pathSeparator)
    }
}

/** Downloads and extracts the pinned dependency tarballs once for all targets. */
abstract class PrepareMpvStaticSourcesTask : DefaultTask() {
    @get:InputFile
    abstract val scriptFile: RegularFileProperty

    @get:Input
    abstract val projectRoot: Property<String>

    @get:Input
    abstract val cacheDir: Property<String>

    @get:OutputDirectory
    abstract val sourcesDir: DirectoryProperty

    @TaskAction
    fun prepare() {
        val root = File(projectRoot.get())
        val python = MpvStatic.pythonExecutable(project)
        val command = listOf(
            python,
            scriptFile.get().asFile.absolutePath,
            "--prepare-sources",
            "--cache-dir", cacheDir.get(),
            "--sources-dir", sourcesDir.get().asFile.absolutePath,
        )
        val process = ProcessBuilder(command)
            .directory(root)
            .redirectErrorStream(true)
            .apply {
                environment()["PATH"] = buildList {
                    if (OperatingSystem.current().isMacOsX) {
                        add("/opt/homebrew/bin")
                        add("/usr/local/bin")
                    }
                    if (OperatingSystem.current().isWindows) {
                        add("C:\\msys64\\mingw64\\bin")
                        add("C:\\msys64\\usr\\bin")
                    }
                    addAll(System.getenv("PATH").orEmpty().split(File.pathSeparator))
                }.distinct().joinToString(File.pathSeparator)
            }
            .start()
        val lines = mutableListOf<String>()
        process.inputStream.bufferedReader().use { reader ->
            while (true) {
                val line = reader.readLine() ?: break
                logger.lifecycle(line)
                lines += line
            }
        }
        val exit = process.waitFor()
        if (exit != 0) {
            throw GradleException(
                "Preparing static mpv sources failed (exit $exit):\n" +
                    lines.takeLast(30).joinToString("\n"),
            )
        }
        if (!sourcesDir.get().asFile.isDirectory) {
            Files.createDirectories(sourcesDir.get().asFile.toPath())
        }
    }
}
