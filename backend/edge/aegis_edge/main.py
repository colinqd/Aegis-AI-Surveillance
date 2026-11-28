from fastapi import FastAPI
from aegis_edge.routers import devices, events

app = FastAPI(title="Aegis Edge API", version="0.2.0")
app.include_router(devices.router)
app.include_router(events.router)


@app.get("/healthz", tags=["system"])
def healthz():
    return {"status": "ok", "service": "aegis-edge"}
