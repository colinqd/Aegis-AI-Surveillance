from fastapi import FastAPI
from aegis_edge import ptz_transport
from aegis_edge.routers import admin, admin_devices, admin_ptz, devices, events, ptz, recordings, storage

app = FastAPI(title="Aegis Edge API", version="0.2.0")

# Enables the MQTT PTZ mirror only when a broker is configured; a no-op otherwise.
ptz_transport.configure_from_environment()
app.include_router(devices.router)
app.include_router(events.router)
app.include_router(recordings.router)
app.include_router(recordings.event_recording_router)
app.include_router(storage.router)
app.include_router(admin.router)
app.include_router(admin_ptz.router)
app.include_router(admin_devices.router)
app.include_router(ptz.router)


@app.get("/healthz", tags=["system"])
def healthz():
    return {"status": "ok", "service": "aegis-edge"}
