plugins {
    id("com.android.application")
}

android {
    namespace = "ru.egorovgames.pulsestation"
    compileSdk = 35

    defaultConfig {
        applicationId = "ru.egorovgames.pulsestation"
        minSdk = 23
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
    }

    buildTypes {
        debug {
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-debug"
        }
        release {
            isMinifyEnabled = false
            // Для локального тестирования. Для распространения потребуется собственная release-подпись.
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
