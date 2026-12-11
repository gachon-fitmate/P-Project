plugins { id("com.android.application") }

android {
    namespace = "kr.fitmate.mirror"
    compileSdk = 36
    defaultConfig {
        applicationId = "kr.fitmate.mirror"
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
