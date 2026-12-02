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
    implementation(project(":core:camera"))
    implementation(project(":core:ai"))
    implementation(project(":core:recording"))
    implementation(project(":core:ptz"))
    implementation(project(":core:network"))
    implementation(project(":core:database"))
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
}
