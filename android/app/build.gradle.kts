// Build settings follow holoscan-core (Apache-2.0): Java only, no AndroidX, minSdk 21, 16 KB page alignment.
plugins {
    alias(libs.plugins.android.application)
}

android {
    namespace = "io.github.foadsf.holoscope"
    compileSdk {
        version = release(37) { minorApiLevel = 0 }
    }
    buildToolsVersion = "37.0.0"
    // r26 supports minSdk 21 and is installed on GitHub runners' sdkmanager.
    ndkVersion = "26.1.10909125"

    defaultConfig {
        applicationId = "io.github.foadsf.holoscope"
        minSdk = 21
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
        ndk {
            abiFilters += listOf("armeabi-v7a", "arm64-v8a", "x86", "x86_64")
        }
        externalNativeBuild {
            cmake {
                arguments += listOf("-DANDROID_STL=c++_static")
                cppFlags += "-std=c++17"
            }
        }
    }

    externalNativeBuild {
        cmake {
            path = file("src/main/cpp/CMakeLists.txt")
            version = "3.22.1"
        }
    }

    // Optional shared debug key: if `debug.keystore` exists next to settings.gradle.kts (gitignored), every machine
    // that has it signs identically; otherwise ~/.android/debug.keystore is used.
    val sharedDebugKey = rootProject.file("debug.keystore")
    if (sharedDebugKey.exists()) {
        signingConfigs {
            getByName("debug") {
                storeFile = sharedDebugKey
                storePassword = "android"
                keyAlias = "androiddebugkey"
                keyPassword = "android"
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    packaging {
        jniLibs {
            useLegacyPackaging = false
        }
    }

    dependenciesInfo {
        includeInApk = false
        includeInBundle = false
    }

    lint {
        abortOnError = false
    }
}

dependencies {
    testImplementation(libs.junit)
    testImplementation(libs.orgjson)
}
