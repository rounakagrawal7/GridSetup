pluginManagement {
    repositories {
        gradlePluginPortal()
        mavenCentral()
        google()
        maven("https://maven.pkg.jetbrains.space/public/p/compose/dev")
    }
}

plugins {
    id("org.gradle.toolchains.foojay-resolver-convention") version "1.0.0"
}

dependencyResolutionManagement {
    repositories {
        mavenCentral()
        google()
        // Required by the embedded desktop WebView (JCEF / JOGL runtime).
        maven("https://jogamp.org/deployment/maven")
    }
}

rootProject.name = "grid-clients"
include(":shared", ":desktopApp", ":androidApp")
