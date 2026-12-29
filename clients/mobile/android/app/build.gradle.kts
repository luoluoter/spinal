import java.net.URI
import java.util.Properties
plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// A trial can coexist with the installed app. Ignore deployment inputs even
// when an operator builds it in an environment set up for distribution.
val bodyPreview = providers.gradleProperty("bodyPreview")
    .map { it.toBooleanStrict() }.orElse(false).get()
// Build the public preview without loading any credentials on the CI runner.
val unsignedPreview = providers.gradleProperty("spinalUnsignedPreview")
    .map { it.toBooleanStrict() }.orElse(false).get()
require(!unsignedPreview || bodyPreview) { "Only the standalone preview may be exported unsigned." }
// A local trial stays offline. Only the public preview build can opt in to
// its own HTTPS channel, independent of the operator's relay and pilot app.
val previewManifest = if (unsignedPreview) {
    providers.gradleProperty("spinalPreviewManifest").orElse("").get()
} else ""
if (previewManifest.isNotEmpty()) {
    val uri = URI(previewManifest)
    require(uri.scheme == "https" && !uri.host.isNullOrBlank() && uri.userInfo == null &&
            uri.query == null && uri.fragment == null && uri.path.endsWith("/android.json"))
}
val releaseSigningVariables = listOf(
    "BODY_ANDROID_KEYSTORE",
    "BODY_ANDROID_STORE_PASSWORD",
    "BODY_ANDROID_KEY_ALIAS",
    "BODY_ANDROID_KEY_PASSWORD",
)
val releaseSigning = releaseSigningVariables.associateWith {
    if (bodyPreview) null else providers.environmentVariable(it).orNull
}
val hasReleaseSigning = releaseSigning.values.all { !it.isNullOrBlank() }
val releaseSigningRequired =
    !bodyPreview && providers.gradleProperty("bodyRequireReleaseSigning").orNull == "true"
check(hasReleaseSigning || (!releaseSigningRequired && releaseSigning.values.all { it == null })) {
    "Configure all BODY_ANDROID_* signing variables before building a distributable APK."
}

// Only an explicit deployment build includes a relay. Never bundle the user profile.
val relay = Properties()
if (!bodyPreview) {
    providers.environmentVariable("BODY_ANDROID_RELAY_CONFIG").orNull?.let { path ->
        file(path).inputStream().use { relay.load(it) }
        require(relay.getProperty("host", "").matches(Regex("[A-Za-z0-9][A-Za-z0-9.-]*")))
    }
}
val relayPort = relay.getProperty("port", "443").toInt()
val relayPin = relay.getProperty("certificateSha256", "")
require(relayPort in 1..65535 && (relayPin.isEmpty() || relayPin.matches(Regex("[a-fA-F0-9]{64}"))))

android {
    buildFeatures { buildConfig = true }
    namespace = "org.body.body_mobile"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        for (board in listOf("ee05", "lcd147")) {
            val publisher = relay.getProperty("${board}PublisherSha256", "").lowercase()
            require(publisher.isEmpty() || publisher.matches(Regex("[a-f0-9]{64}")))
            buildConfigField("String", "${board.uppercase()}_PUBLISHER", "\"$publisher\"")
        }
        buildConfigField("String", "RELAY_HOST", "\"${relay.getProperty("host", "")}\"")
        buildConfigField("int", "RELAY_PORT", relayPort.toString())
        buildConfigField("String", "RELAY_PIN", "\"$relayPin\"")
        applicationId = "org.body.body_mobile"
        if (bodyPreview) {
            applicationIdSuffix = ".preview"
            // Pi and the Flutter trial are arm64-only. Other JNI dependencies
            // would otherwise advertise devices that cannot launch the trial.
            ndk {
                abiFilters.clear()
                abiFilters.add("arm64-v8a")
            }
        }
        manifestPlaceholders["bodyAppLabel"] = if (bodyPreview) "Spinal 试玩" else "body_mobile"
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
        manifestPlaceholders["bodyAppUpdateManifest"] =
            if (bodyPreview) previewManifest else providers.gradleProperty("bodyAppUpdateManifest").orElse("").get()
    }

    externalNativeBuild {
        cmake {
            path = file("src/main/cpp/CMakeLists.txt")
            version = "3.22.1"
        }
    }

    if (hasReleaseSigning) {
        signingConfigs.create("distribution") {
            storeFile = file(releaseSigning.getValue("BODY_ANDROID_KEYSTORE")!!)
            storePassword = releaseSigning.getValue("BODY_ANDROID_STORE_PASSWORD")
            keyAlias = releaseSigning.getValue("BODY_ANDROID_KEY_ALIAS")
            keyPassword = releaseSigning.getValue("BODY_ANDROID_KEY_PASSWORD")
        }
    }
    buildTypes {
        release {
            val signingName = if (hasReleaseSigning) "distribution" else "debug"
            signingConfig = if (unsignedPreview) null else signingConfigs.getByName(signingName)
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

dependencies {
    // Decode pairing codes locally, including on phones without Play Services.
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
}

// arm64 pilot. Android installs the native executable into nativeLibraryDir.
val piOutput = project.file("../../build/pi-runtime")
val preparePi by tasks.registering(Exec::class) {
    workingDir(project.file("../.."))
    commandLine("python3", "tool/pi/android.py")
    inputs.files(project.file("../../tool/pi/android.py"), project.file("../../tool/pi/android.lock.json"))
    outputs.dir(piOutput)
}
android {
    sourceSets["main"].jniLibs.srcDir(piOutput.resolve("jniLibs"))
    sourceSets["main"].assets.srcDir(piOutput.resolve("assets"))
    packaging.jniLibs.useLegacyPackaging = true
}
tasks.named("preBuild").configure { dependsOn(preparePi) }
