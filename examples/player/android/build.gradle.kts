plugins {
    alias(libs.plugins.android.application)
}

android {
    namespace = "cn.enaium.mpv.example.player.jvm"
    compileSdk = 37
    defaultConfig {
        applicationId = "cn.enaium.mpv.example.player.jvm"
        minSdk = 24
        targetSdk = 36
        versionCode = 1
        versionName = "1.0"
    }
    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    sourceSets["main"].assets.srcDir("../src/commonMain/resources")
    // libmpv and its native dependency closure are packaged transitively by
    // :android-jvm, so the APK needs no manual jniLibs copying.
}

dependencies {
    implementation(project(":examples:player"))
    implementation(libs.sdl.kmp)
    implementation(libs.sdl.kmp.android.jvm)
}
