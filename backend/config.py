import os
from pathlib import Path
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    inference_base_url: str = "http://127.0.0.1:8081/v1"
    inference_api_key: str = field(default="", repr=False)

    state_db_path: Path = field(default_factory=lambda: Path.home() / ".local/share/reinsmith/state.sqlite3")

    def __post_init__(self):
        url = urlsplit(self.inference_base_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
        ):
            raise ValueError("Inference base URL must be an HTTP(S) API URL without credentials, query or fragment.")
        if url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Remote inference endpoints must use HTTPS.")

    @classmethod
    def from_env(cls):
        return cls(
            inference_base_url=os.getenv(
                "REINSMITH_INFERENCE_BASE_URL", "http://127.0.0.1:8081/v1"
            ),
            inference_api_key=os.getenv("REINSMITH_INFERENCE_API_KEY", ""),
            state_db_path=Path(os.getenv("REINSMITH_STATE_DB", str(Path.home() / ".local/share/reinsmith/state.sqlite3"))),
        )
