import asyncio
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.launcher import Launcher, LauncherError, LaunchRequest
from backend.main import create_app


def test_discovery(tmp_path, monkeypatch):
    monkeypatch.setenv("REINSMITH_MODELS_DIR", str(tmp_path))
    (tmp_path / "model.gguf").touch()
    (tmp_path / "mmproj-model.gguf").touch()
    (tmp_path / "split-00001-of-00002.gguf").touch()
    (tmp_path / "split-00002-of-00002.gguf").touch()
    (tmp_path / "snapshot.gguf").symlink_to(tmp_path / "model.gguf")
    (tmp_path / "outside.gguf").symlink_to(Path(sys.executable))
    launcher = Launcher(Settings())
    assert {m["id"] for m in launcher.models()} == {
        "model.gguf", "split-00001-of-00002.gguf", "snapshot.gguf"
    }


def test_remote_disabled():
    with TestClient(create_app(Settings("https://example.com/v1")), base_url="http://localhost") as client:
        assert not client.get("/api/launcher/status").json()["enabled"]
        assert client.post("/api/launcher/start", json={"model": "model.gguf"}).status_code == 409


def test_cross_origin_denied():
    with TestClient(create_app(Settings()), base_url="http://localhost") as client:
        assert client.post("/api/launcher/stop", headers={"Origin": "https://example.com"}).status_code == 403
        assert client.get("/api/launcher/status", headers={"Host": "evil.example"}).status_code == 403


def test_owned_process_lifecycle(tmp_path, monkeypatch):
    binary = tmp_path / "fake-server"
    binary.write_text(f"#!{sys.executable}\nimport time\nprint('ready', flush=True)\ntime.sleep(60)\n")
    binary.chmod(0o755)
    (tmp_path / "model.gguf").touch()
    monkeypatch.setenv("REINSMITH_LLAMA_BINARY", str(binary))
    monkeypatch.setenv("REINSMITH_MODELS_DIR", str(tmp_path))

    async def run():
        launcher = Launcher(Settings("http://127.0.0.1:0/v1"))
        # Stub the port check using an unused ephemeral port obtained from the OS.
        server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
        launcher.port = server.sockets[0].getsockname()[1]
        server.close()
        await server.wait_closed()
        try:
            with pytest.raises(LauncherError):
                await launcher.start(LaunchRequest(model="../outside.gguf"))
            assert (await launcher.start(LaunchRequest(model="model.gguf")))["running"]
            with pytest.raises(LauncherError):
                await launcher.start(LaunchRequest(model="model.gguf"))
            for _ in range(100):
                if "ready" in launcher.logs:
                    break
                await asyncio.sleep(.02)
            assert "ready" in launcher.logs
        finally:
            assert not (await launcher.stop())["running"]
    asyncio.run(run())
