# Aegis AI Surveillance

Aegis is a local-first, edge-first intelligent surveillance platform for Android capture devices and Linux NAS, designed for hybrid Central + site-local Edge deployment.

## Project status

The repository contains an evolving implementation across Android, Site Edge, NAS deployment, Web Admin and ESP32 PTZ foundations. It is a development project, not a production-ready product. Check the current design baseline and phase acceptance gates before promoting any component.

## Project design baseline

The authoritative project-level design index is [Aegis Project Design Baseline V1.0](docs/baseline/README.md). It covers:
- System architecture and trust boundaries;
- Software module responsibilities;
- Data model and lifecycle;
- REST API, MQTT and device message contracts;
- WebRTC real-time media and control-plane direction;
- Edge AI, privacy and security;
- NAS deployment, operations and disaster recovery;
- Development roadmap, current status and acceptance gates.

## Architecture decisions

- Hybrid Central + site-local Edge architecture.
- Edge-first AI inference, prioritizing Android/site-local processing.
- Linux NAS stores recordings and site-local sensitive data.
- H.264/AVC video with MP4 segmented recording.
- Local-first privacy: raw video, face images, embeddings and evidence remain site-local by default.
- Continuous segmented recording combined with event-driven protection and indexing.
- ESP32 controls a two-axis pan/tilt mount; Android performs visual detection and tracking.
- Real-time media is planned around WebRTC; management and device APIs remain authenticated HTTPS.
- MG996R servos require an independent adequately rated supply and mechanical load validation.

## Repository layout

    android/                 Android application and modules
    backend/edge/            Site-local Edge API and services
    backend/central/         Planned Central management services
    firmware/esp32-ptz/      ESP32 pan/tilt firmware
    deploy/                  Docker Compose and deployment configuration
    docs/                    Architecture, baseline, API, security and hardware docs
    shared/                  Shared schemas and protocol definitions
    web-admin/               Site administration console

## Development and validation

Start with docs/baseline/README.md. For NAS staging, follow docs/deployment/init-025-staging-acceptance.md. For target Android hardware, follow android/docs/INIT-025-physical-device-soak.md.

A successful CI build does not establish physical device, live NAS, AI accuracy, WebRTC, 24/7 operation or production acceptance. See docs/baseline/08-roadmap-and-acceptance.md for the current validation gates.

## Safety and privacy

Do not commit credentials, enrollment codes, device/site-user tokens, private keys, face images, face embeddings, recordings or production environment files. Keep local secret files excluded by gitignore. Do not disable TLS certificate or hostname validation to work around connection errors.
