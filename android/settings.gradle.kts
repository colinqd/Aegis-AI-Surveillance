pluginManagement {
    repositories { google(); mavenCentral(); gradlePluginPortal() }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories { google(); mavenCentral() }
}
rootProject.name = "Aegis"
include(":app")
include(":core:camera")
include(":core:ai")
include(":core:recording")
include(":core:ptz")
include(":core:network")
include(":core:database")
