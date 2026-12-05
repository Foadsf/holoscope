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
        // G-RAW-1's step bound, one copy shared with the Python judges (python/holoscope/gates/raw.py).
        val stepBound = groovy.json.JsonSlurper()
            .parse(rootProject.file("../python/holoscope/gates/raw_step_bound.json")) as Map<*, *>
        buildConfigField("long", "RAW_STEP_NUM", "${stepBound["num"]}L")
        buildConfigField("long", "RAW_STEP_DEN", "${stepBound["den"]}L")
        buildConfigField("long", "RAW_STEP_CAP_NS", "${stepBound["cap_ns"]}L")
    }

    buildFeatures {
        buildConfig = true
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

    // Every API above minSdk must be guarded: NewApi is an error, so an unguarded Camera2 key fails the build
    // before an old emulator crashes on it (API 21: LENS_INTRINSIC_CALIBRATION, PR #3). lintGate below enforces it.
    lint {
        error += "NewApi"
        abortOnError = true
        checkReleaseBuilds = false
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

// AGP 9.4's lintDebug writes error-level findings to its report but still succeeds (abortOnError was observed not to
// stop it), so lintGate reads the SARIF report and fails on any error. CI runs it; run it before pushing app changes.
tasks.register("lintGate") {
    dependsOn("lintDebug")
    val sarif = layout.buildDirectory.file("reports/lint-results-debug.sarif")
    inputs.file(sarif)
    doLast {
        val text = sarif.get().asFile.readText()
        val errors = Regex("\"level\"\\s*:\\s*\"error\"").findAll(text).count()
        if (errors > 0) throw GradleException("lint: $errors error(s); see app/build/reports/lint-results-debug.txt")
        println("lintGate: no lint errors")
    }
}