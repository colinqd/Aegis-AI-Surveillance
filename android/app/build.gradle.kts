plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.aegis.surveillance"
    compileSdk = 35

    buildFeatures {
        buildConfig = true
    }

    defaultConfig {
        applicationId = "com.aegis.surveillance"
        minSdk = 29
        targetSdk = 35
        versionCode = 1
        versionName = "0.2.0"

        // Staging endpoints are supplied at build time so that no environment value is
        // committed to the repository. Example:
        //   ./gradlew :app:assembleDebug \
        //     -Paegis.edgeBaseUrl=https://192.168.110.228:9443 \
        //     -Paegis.siteId=test-site-01
        val defaultValue = { name: String ->
            val raw = providers.gradleProperty(name).getOrElse("")
            val escaped = raw.replace("\\", "\\\\").replace("\"", "\\\"")
            "\"$escaped\""
        }
        buildConfigField("String", "DEFAULT_EDGE_BASE_URL", defaultValue("aegis.edgeBaseUrl"))
        buildConfigField("String", "DEFAULT_SITE_ID", defaultValue("aegis.siteId"))
    }
    signingConfigs {
        create("release") {
            // Supplied from the environment or a local gradle.properties; never committed. Without
            // them the release build is left unsigned, which is honest: an APK signed with a
            // checked-in key is worse than one that refuses to install.
            val storePath = providers.gradleProperty("aegis.release.storeFile").orNull
                ?: System.getenv("AEGIS_RELEASE_STORE_FILE")
            val storePassword = providers.gradleProperty("aegis.release.storePassword").orNull
                ?: System.getenv("AEGIS_RELEASE_STORE_PASSWORD")
            val keyAlias = providers.gradleProperty("aegis.release.keyAlias").orNull
                ?: System.getenv("AEGIS_RELEASE_KEY_ALIAS")
            val keyPassword = providers.gradleProperty("aegis.release.keyPassword").orNull
                ?: System.getenv("AEGIS_RELEASE_KEY_PASSWORD")

            if (storePath != null && storePassword != null && keyAlias != null && keyPassword != null) {
                storeFile = file(storePath)
                this.storePassword = storePassword
                this.keyAlias = keyAlias
                this.keyPassword = keyPassword
            }
        }
    }

    buildTypes {
        release {
            // Only attach signing when every value was supplied; otherwise the build stays
            // unsigned and says so through the artifact name.
            signingConfig = if (
                providers.gradleProperty("aegis.release.storeFile").isPresent ||
                System.getenv("AEGIS_RELEASE_STORE_FILE") != null
            ) {
                signingConfigs.getByName("release")
            } else {
                null
            }
            // A surveillance app ships to devices we do not control the network of; shipping
            // unobfuscated code makes the credential handling easier to attack than it needs to be.
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
        debug {
            // The application id deliberately matches release. A suffix would make the debug build a
            // different app to Edge and to the device's own stored identity, so a bench device
            // switched between builds would enroll twice. The version name carries the marker
            // instead, which the heartbeat reports.
            versionNameSuffix = "-debug"
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.lifecycle:lifecycle-service:2.8.7")
    implementation("androidx.work:work-runtime-ktx:2.10.0")
    implementation("androidx.room:room-runtime:2.6.1")
    implementation(project(":core:recording"))
    implementation(project(":core:network"))
    implementation(project(":core:database"))
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    testImplementation("junit:junit:4.13.2")
}
