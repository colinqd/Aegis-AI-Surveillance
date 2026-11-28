# Aegis AI Surveillance

A local-first, edge-first intelligent surveillance platform for Android devices and Linux NAS.

## Project status

This repository is being initialized. The initial implementation will be delivered incrementally; components are not production-ready until their tests and deployment checks pass.

## Architecture decisions

- Hybrid Central + site-local Edge architecture.
- Android performs camera capture and edge AI inference.
- Linux NAS stores recordings and site-local sensitive data.
- H.264 recording with event-driven capture.
- Local-first privacy: face images, embeddings, raw recordings, and evidence paths remain site-local.
- ESP32 controls a two-axis pan/tilt mount; Android performs visual tracking.
- MG996R servos require an independent adequately rated supply and mechanical load validation.

## Repository layout

    android/                 Android application and modules
    backend/edge/            Site-local Edge API and services
    backend/central/         Central management API
    firmware/esp32-ptz/      ESP32 pan/tilt firmware
    deploy/                  Docker Compose and deployment configuration
    docs/                    Architecture, API, security, and hardware docs
    shared/                  Shared schemas and protocol definitions

## Safety and privacy

Do not commit credentials, device tokens, private keys, face images, face embeddings, or recordings. Use local secret files excluded by gitignore.

## Development

See docs/architecture/overview.md for the architecture and implementation plan.
