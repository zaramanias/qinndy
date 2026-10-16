import java.util.Properties

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Signing secrets stay in the ignored local file, never in this build script.
val releaseProperties = Properties()
val releasePropertiesFile = rootProject.file("key.properties")
val hasReleaseKey = releasePropertiesFile.isFile
if (hasReleaseKey) {
    releasePropertiesFile.inputStream().use { releaseProperties.load(it) }
    require(listOf("storeFile", "storePassword", "keyAlias", "keyPassword").all {
        !releaseProperties.getProperty(it).isNullOrBlank()
    }) { "Incomplete Android key.properties signing configuration" }
}
val testSigning = providers.gradleProperty("qinndyTestSigning").orNull == "true"

android {
    namespace = "com.qinndy.mobile"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "com.qinndy.mobile"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        if (hasReleaseKey) {
            create("release") {
                storeFile = file(releaseProperties.getProperty("storeFile"))
                storePassword = releaseProperties.getProperty("storePassword")
                keyAlias = releaseProperties.getProperty("keyAlias")
                keyPassword = releaseProperties.getProperty("keyPassword")
            }
        }
    }
    buildTypes {
        release {
            signingConfig = when {
                hasReleaseKey -> signingConfigs.getByName("release")
                testSigning -> signingConfigs.getByName("debug")
                else -> null
            }
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}

// Refuse accidental unsigned/public releases. Test signing is an explicit opt-in.
val verifyQinndySigning = tasks.register("verifyQinndySigning") {
    doLast {
        check(hasReleaseKey || testSigning) {
            "Configure android/key.properties or explicitly opt in to qinndyTestSigning for internal testing."
        }
    }
}
tasks.configureEach {
    if (name in listOf("assembleRelease", "bundleRelease", "packageRelease")) {
        dependsOn(verifyQinndySigning)
    }
}

// Bundled on-device Latin model: first-use OCR needs no model download/server.
dependencies {
    implementation("com.google.mlkit:text-recognition:16.0.1")
    testImplementation("junit:junit:4.13.2")
}
