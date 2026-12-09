"""Manage only the local llama-server child owned by this application."""
import asyncio
import os
import re
from collections import deque
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, Field


class LaunchRequest(BaseModel):
    model: str
    devices: str = Field(default="Vulkan0,Vulkan1", pattern=r"^[A-Za-z0-9_]+(,[A-Za-z0-9_]+)*$")
    context: int = Field(default=16384, ge=512, le=262144)
    gpu_layers: int = Field(default=999, ge=0, le=999)


class LauncherError(Exception):
    pass


class Launcher:
    def __init__(self, settings):
        url = urlsplit(settings.inference_base_url)
        self.enabled = (
            url.scheme == "http" and url.hostname == "127.0.0.1"
            and url.path.rstrip("/") == "/v1" and not settings.inference_api_key
        )
        self.port = url.port or 80
        self.binary = Path(os.getenv("REINSMITH_LLAMA_BINARY", "~/Software/llama.cpp/build/bin/llama-server")).expanduser()
        self.root = Path(os.getenv("REINSMITH_MODELS_DIR", "~/AI/models")).expanduser()
        self.devices = os.getenv("REINSMITH_LLAMA_DEVICES", "Vulkan0,Vulkan1")
        self.process = None
        self.reader = None
        self.logs = deque(maxlen=300)
        self.lock = asyncio.Lock()
        self.command = []
        self.model = None

    def models(self):
        if not self.enabled or not self.root.is_dir():
            return []
        result = []
        root = self.root.resolve()
        for path in sorted(root.rglob("*.gguf")):
            try:
                if not path.is_file() or not path.resolve().is_relative_to(root):
                    continue
            except OSError:
                continue
            if path.name.lower().startswith("mmproj"):
                continue
            shard = re.search(r"-(\d{5})-of-\d{5}\.gguf$", path.name)
            if shard and shard.group(1) != "00001":
                continue
            result.append({"id": str(path.relative_to(root)), "name": path.name})
        return result

    def status(self):
        running = self.process is not None and self.process.returncode is None
        return {
            "enabled": self.enabled,
            "binary_ready": self.binary.is_file() and os.access(self.binary, os.X_OK),
            "model_directory": str(self.root),
            "default_devices": self.devices,
            "port": self.port,
            "running": running,
            "pid": self.process.pid if running else None,
            "exit_code": self.process.returncode if self.process else None,
            "model": self.model,
            "command": self.command,
            "logs": list(self.logs),
        }

    async def _read_logs(self, process):
        while True:
            line = await process.stdout.readline()
            if not line:
                break
            self.logs.append(line.decode(errors="replace").rstrip()[:4000])
        await process.wait()

    async def start(self, request):
        async with self.lock:
            if not self.enabled:
                raise LauncherError("Launcher requires an unauthenticated local IPv4 loopback inference endpoint.")
            if self.process and self.process.returncode is None:
                raise LauncherError("A managed server is already running.")
            if self.reader:
                await self.reader
            if not self.binary.is_file() or not os.access(self.binary, os.X_OK):
                raise LauncherError("llama-server executable not found. Check REINSMITH_LLAMA_BINARY.")
            if request.model not in {model["id"] for model in self.models()}:
                raise LauncherError("Select a GGUF model from the configured model directory.")
            try:
                _, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", self.port), timeout=1)
            except (OSError, TimeoutError):
                pass
            else:
                writer.close()
                await writer.wait_closed()
                raise LauncherError(f"Port {self.port} is already occupied. Stop the external server first.")
            self.command = [
                str(self.binary), "--model", str(self.root.resolve() / request.model),
                "--device", request.devices, "--n-gpu-layers", str(request.gpu_layers),
                "--split-mode", "layer", "--ctx-size", str(request.context),
                "--host", "127.0.0.1", "--port", str(self.port),
            ]
            self.logs.clear()
            try:
                self.process = await asyncio.create_subprocess_exec(
                    *self.command, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT, limit=1024*1024,
                )
            except OSError as exc:
                raise LauncherError(f"Could not launch llama-server: {exc.strerror}") from exc
            self.model = request.model
            self.reader = asyncio.create_task(self._read_logs(self.process))
            return self.status()

    async def stop(self):
        async with self.lock:
            if self.process and self.process.returncode is None:
                try:
                    self.process.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(self.process.wait(), timeout=10)
                except TimeoutError:
                    try:
                        self.process.kill()
                    except ProcessLookupError:
                        pass
                    await self.process.wait()
            if self.reader:
                await self.reader
            return self.status()
