from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

VERSION = "0.0.1"
FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
app = FastAPI(title="Reinsmith", version=VERSION)


@app.get("/api/health")
async def health():
    return {"status": "ok", "version": VERSION}


app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
