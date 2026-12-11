import java.net.URLEncoder
import java.security.MessageDigest
import java.security.cert.CertificateFactory
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

plugins { id("com.android.application") }

// -PclosetHost=<서버:포트> -PclosetKeyFile=<사이트 key 파일>: 주소를 넣어 만든다. 설치만 하면 빈 옷장이 생긴다.
// closetHost 만 주면 그 서버의 실제 옷장을 여는 앱: 처음 한 번 key 만 묻는다. -PclosetMain 을 더하면 key 까지 들어가 바로 열린다
// (그 파일을 가진 사람은 누구나 실제 옷장을 연다. 공개된 곳에 올리지 말 것)
// closetKeyFile 로 들어가는 것은 key 가 아니라 새 옷장을 만드는 열쇠(../web/gate.js 의 joinKey). 주지 않으면 처음에 주소를 묻는 앱이 된다
val closetAddress = providers.gradleProperty("closetHost").map { host ->
    val key = providers.gradleProperty("closetKeyFile").orNull?.let { file(it).readText().trim() }
    if (key == null) return@map "https://$host/"
    if (providers.gradleProperty("closetMain").isPresent) return@map "https://$host/?key=" + URLEncoder.encode(key, "UTF-8")
    val mac = Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key.toByteArray(), "HmacSHA256")) }
    "https://$host/?join=" + mac.doFinal("join".toByteArray()).joinToString("") { "%02x".format(it) }
}.getOrElse("")
// -PclosetCertFile=<사이트 인증서 pem>: 처음 열 때부터 이 인증서인 서버만 믿는다(집 밖에서도 쓰는 앱)
val closetCert = providers.gradleProperty("closetCertFile").map { path ->
    val pem = file(path).readText()
    val cert = pem.substring(pem.indexOf("-----BEGIN CERTIFICATE-----")).byteInputStream().use {
        CertificateFactory.getInstance("X.509").generateCertificate(it)
    }
    MessageDigest.getInstance("SHA-256").digest(cert.encoded).joinToString("") { "%02x".format(it) }
}.getOrElse("")

android {
    namespace = "kr.fitmate.mirror"
    compileSdk = 36
    defaultConfig {
        applicationId = "kr.fitmate.mirror"
        minSdk = 26
        targetSdk = 36
        versionCode = 4
        versionName = "3.0"
        resValue("string", "closet_address", closetAddress)
        resValue("string", "closet_cert", closetCert)
    }
    buildFeatures { resValues = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
