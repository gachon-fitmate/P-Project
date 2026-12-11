import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

plugins { id("com.android.application") }

// -PclosetHost=<서버:포트> -PclosetKeyFile=<사이트 key 파일>: 주소를 넣어 만든다. 설치만 하면 빈 옷장이 생긴다.
// 들어가는 것은 key 가 아니라 새 옷장을 만드는 열쇠(../web/gate.js 의 joinKey). 주지 않으면 처음에 주소를 묻는 앱이 된다
val closetAddress = providers.gradleProperty("closetHost").map { host ->
    val key = file(providers.gradleProperty("closetKeyFile").get()).readText().trim()
    val mac = Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key.toByteArray(), "HmacSHA256")) }
    "https://$host/?join=" + mac.doFinal("join".toByteArray()).joinToString("") { "%02x".format(it) }
}.getOrElse("")

android {
    namespace = "kr.fitmate.mirror"
    compileSdk = 36
    defaultConfig {
        applicationId = "kr.fitmate.mirror"
        minSdk = 26
        targetSdk = 36
        versionCode = 2
        versionName = "2.0"
        resValue("string", "closet_address", closetAddress)
    }
    buildFeatures { resValues = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
