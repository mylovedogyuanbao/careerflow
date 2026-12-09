import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
}

android {
    namespace = "com.yingyue.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.yingyue.app"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0-beta"
        // 云端地址；登录页可改
        // 云端地址从 local.properties 的 yy.server 读取（不提交）；登录页也可改
        val props = Properties().apply {
            val f = rootProject.file("local.properties")
            if (f.exists()) f.inputStream().use { load(it) }
        }
        buildConfigField("String", "DEFAULT_SERVER", "\"${props.getProperty("yy.server", "http://10.0.2.2:8443")}\"")
    }

    // 几种界面风格可同时装在一台手机上对比：g = 曲线图表风（默认包名），h = 表盘夜空风（.night），f = 温暖安心风（.warm）
    flavorDimensions += "style"
    productFlavors {
        create("g") {
            dimension = "style"
            buildConfigField("String", "STYLE", "\"g\"")
            resValue("string", "app_name", "应约")
        }
        create("h") {
            dimension = "style"
            applicationIdSuffix = ".night"
            buildConfigField("String", "STYLE", "\"h\"")
            resValue("string", "app_name", "应约·夜空")
        }
        create("f") {
            dimension = "style"
            applicationIdSuffix = ".warm"
            buildConfigField("String", "STYLE", "\"f\"")
            resValue("string", "app_name", "应约·暖阳")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures {
        compose = true
        buildConfig = true
    }
}

dependencies {
    val bom = platform("androidx.compose:compose-bom:2024.10.01")
    implementation(bom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended:1.7.5")
    implementation("androidx.compose.ui:ui-tooling-preview")
    debugImplementation("androidx.compose.ui:ui-tooling")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.navigation:navigation-compose:2.8.4")
    implementation("androidx.work:work-runtime-ktx:2.9.1")
    implementation("com.squareup.retrofit2:retrofit:2.11.0")
    implementation("com.squareup.retrofit2:converter-kotlinx-serialization:2.11.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
}
