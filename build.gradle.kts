import cn.enaium.mpv.build.BuildStaticMpvTask
import cn.enaium.mpv.build.MpvStatic
import cn.enaium.mpv.build.PrepareMpvStaticSourcesTask

plugins {
    alias(libs.plugins.kotlin.multiplatform) apply false
    alias(libs.plugins.kotlin.jvm) apply false
    alias(libs.plugins.maven.publish) apply false
    alias(libs.plugins.android.application) apply false
    alias(libs.plugins.android.library) apply false
    alias(libs.plugins.android.kmp.library) apply false
}

// ==================== Project coordinates ====================
allprojects {
    group = "cn.enaium.mpv"
    // <kmp version>-fixed.<pinned upstream library version>
    version = "1.0.1-fixed.0.42.0"
}

// ==================== Static libmpv ====================
// `native/build_mpv.py` builds mpv + FFmpeg + libass + libplacebo and their
// static dependencies from pinned source tarballs, then merges everything into
// one self-contained libmpv.a per target. The archive is embedded directly in
// the Kotlin/Native klib and linked into the single JNI shared library.
val staticMpvScript = rootProject.file("native/build_mpv.py")

val prepareMpvStaticSources = tasks.register<PrepareMpvStaticSourcesTask>("prepareMpvStaticSources") {
    group = "build"
    description = "Downloads and extracts the pinned sources used for static libmpv builds."
    scriptFile.set(staticMpvScript)
    projectRoot.set(rootProject.projectDir.absolutePath)
    cacheDir.set(MpvStatic.cacheDir(rootProject).absolutePath)
    sourcesDir.set(MpvStatic.sourcesDir(rootProject))
}

MpvStatic.targets.forEach { target ->
    tasks.register<BuildStaticMpvTask>(MpvStatic.taskName(target)) {
        group = "build"
        description = "Builds the merged static libmpv.a for $target."
        targetName.set(target)
        projectRoot.set(rootProject.projectDir.absolutePath)
        scriptFile.set(staticMpvScript)
        cacheDir.set(MpvStatic.cacheDir(rootProject).absolutePath)
        sourcesDir.set(MpvStatic.sourcesDir(rootProject).absolutePath)
        workDir.set(MpvStatic.workDir(rootProject, target).absolutePath)
        outputDir.set(MpvStatic.archiveDir(rootProject, target))
        dependsOn(prepareMpvStaticSources)
        onlyIf { MpvStatic.isBuildable(rootProject, target) }
    }
}
