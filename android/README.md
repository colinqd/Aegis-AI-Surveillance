# Android application

This directory contains the initial multi-module Android project structure.

## Modules

- `:app`: application entry point and camera foreground-service baseline.
- `:core:camera`: CameraX dependencies and camera state contract.
- `:core:ai`: TensorFlow Lite dependency and inference interface.
- `:core:recording`: CameraX video dependency and event recording policy.
- `:core:ptz`: bounded visual tracking controller.
- `:core:network`: Edge REST endpoint and MQTT topic helpers.
- `:core:database`: Room local event persistence.

## Build

Open this directory in Android Studio with JDK 17 and a compatible Android SDK (API 35). The Gradle wrapper is not included yet; use Android Studio's Gradle import or generate a wrapper with a locally installed Gradle distribution.

## Current limitations

The foreground service currently demonstrates notification and service lifecycle only; it does not open the camera or record video. The AI interface has no model implementation. Room currently contains only the local event table and is not yet wired to a sync worker. Network helpers define paths/topics but do not implement enrollment, secure token storage, MQTT TLS configuration, or API calls. Validate on physical target devices and account for OEM background execution restrictions before claiming 24/7 reliability.
