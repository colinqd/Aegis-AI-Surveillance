plugins {
    id("com.android.library")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.kapt")
}
android {
    namespace = "com.aegis.core.database"
    compileSdk = 35
    testOptions { unitTests.isIncludeAndroidResources = true }
    defaultConfig {
        minSdk = 29
        // Required for instrumented tests: without it the test process never starts.
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        // Schemas are the migration contract: checked into the repo and diffed between versions.
        javaCompileOptions {
            annotationProcessorOptions { arguments["room.schemaLocation"] = "$projectDir/schemas" }
        }
    }
    sourceSets { getByName("androidTest").assets.srcDirs(files("$projectDir/schemas")) }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
dependencies {
    implementation("androidx.room:room-runtime:2.6.1")
    implementation("androidx.room:room-ktx:2.6.1")
    kapt("androidx.room:room-compiler:2.6.1")
    androidTestImplementation(project(":core:database"))
    androidTestImplementation("androidx.room:room-testing:2.6.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
}
