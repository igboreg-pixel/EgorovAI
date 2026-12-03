# Android WebView project

Package ID: `ru.egorovgames.pulsestation`

The Android wrapper loads the offline HTML game from `app/src/main/assets/index.html`. No network permission is declared. It is a portrait, fullscreen, immersive WebView application. The supplied debug/release Gradle config uses the debug keystore; do not distribute this as a signed production release.

## Build

1. Open the `android/` folder in Android Studio.
2. Accept Gradle sync and install Android SDK Platform 35 / Build Tools if missing.
3. Run `app > Tasks > build > assembleDebug`, or execute `scripts/BUILD_APK.ps1` from the project root once Gradle and SDK are available.
4. Expected output: `android/app/build/outputs/apk/debug/app-debug.apk`.

A prebuilt APK is not included because the current artifact-building environment does not contain Android SDK or Gradle. The Android source project is prepared for a local build.


The offline app includes both `assets/index.html` and `assets/assets/station-keyart.webp`; no external image host is required.
