plugins { id("com.android.application") }

android {
    namespace = "kr.fitmate.light"
    compileSdk = 36
    defaultConfig {
        applicationId = "kr.fitmate.light"
        minSdk = 26
        targetSdk = 36
        versionCode = 1
        versionName = "1.0"
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies { implementation("com.squareup.okhttp3:okhttp:4.12.0") }
