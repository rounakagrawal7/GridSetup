import org.gradle.jvm.toolchain.JavaLanguageVersion

plugins {
    kotlin("jvm")
    id("org.jetbrains.compose")
    id("org.jetbrains.kotlin.plugin.compose")
}

kotlin {
    jvmToolchain(21)
}

val java21Home = javaToolchains
    .launcherFor { languageVersion.set(JavaLanguageVersion.of(21)) }
    .get()
    .metadata
    .installationPath
    .asFile
    .absolutePath

dependencies {
    implementation(project(":shared"))
    implementation(compose.desktop.currentOs)
    implementation(compose.material3)
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-swing:1.11.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.13.0")
    // Embedded Command Deck browser (KCEF / JCEF) inside the Compose window.
    implementation("io.github.kevinnzou:compose-webview-multiplatform:2.0.3")
}

// AG-UI 0.4.1 is built against kotlinx-datetime 0.6.x. Compose Material3
// pulls 0.7.x, where Clock moved; keep the SDK's expected API at runtime.
configurations.all {
    resolutionStrategy.force(
        "org.jetbrains.kotlinx:kotlinx-datetime:0.6.2",
        "org.jetbrains.kotlinx:kotlinx-datetime-jvm:0.6.2",
    )
}

val webViewJvmArgs = buildList {
    add("--add-opens"); add("java.desktop/sun.awt=ALL-UNNAMED")
    add("--add-opens"); add("java.desktop/java.awt.peer=ALL-UNNAMED")
    add("--add-exports"); add("java.base/java.lang=ALL-UNNAMED")
    add("--add-exports"); add("java.desktop/sun.awt=ALL-UNNAMED")
    add("--add-exports"); add("java.desktop/sun.java2d=ALL-UNNAMED")
    if (System.getProperty("os.name").lowercase().contains("mac")) {
        add("--add-opens"); add("java.desktop/sun.lwawt=ALL-UNNAMED")
        add("--add-opens"); add("java.desktop/sun.lwawt.macosx=ALL-UNNAMED")
    }
}

compose.desktop {
    application {
        mainClass = "ai.grid.desktop.MainKt"
        javaHome = java21Home
        jvmArgs += webViewJvmArgs
        nativeDistributions {
            packageName = "GRID"
            packageVersion = "3.2.1"
            description = "GRID local-first AI agent"
            vendor = "GRID"
            // Compose's jlink runtime omits java.net.http by default, but the
            // desktop host client uses java.net.http.HttpClient for health
            // checks, approvals and Command Deck session exchange.
            modules("java.net.http")
        }
    }
}

afterEvaluate {
    tasks.withType<JavaExec>().configureEach {
        jvmArgs(webViewJvmArgs)
    }
}
