import httpx
import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app


def test_remote_models_and_auth():
    def handler(request):
        assert str(request.url) == "https://example.com/proxy/v1/models"
        assert request.headers["Authorization"] == "Bearer test-key"
        return httpx.Response(200, json={"data": [{"id": "test-model", "owned_by": "test"}]})

    settings = Settings("https://example.com/proxy/v1", "test-key")
    with TestClient(create_app(settings, httpx.MockTransport(handler))) as client:
        response = client.get("/api/inference/models")
        assert response.status_code == 200
        assert response.json() == [{"id": "test-model"}]


def test_local_models_without_auth():
    def handler(request):
        assert str(request.url) == "http://127.0.0.1:8081/v1/models"
        assert "Authorization" not in request.headers
        return httpx.Response(200, json={"data": []})

    with TestClient(create_app(Settings(), httpx.MockTransport(handler))) as client:
        assert client.get("/api/inference/models").json() == []


@pytest.mark.parametrize("status", [401, 503])
def test_upstream_http_error(status):
    def handler(request):
        return httpx.Response(status, text="private upstream details")

    with TestClient(create_app(Settings(), httpx.MockTransport(handler))) as client:
        response = client.get("/api/inference/models")
        assert response.status_code == 502
        assert response.json() == {"detail": f"Inference server returned HTTP {status}."}


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
def test_unreachable_server(error):
    def handler(request):
        raise error("private details", request=request)

    with TestClient(create_app(Settings(), httpx.MockTransport(handler))) as client:
        response = client.get("/api/inference/models")
        assert response.status_code == 502
        assert "private details" not in response.text
        assert client.get("/api/health").status_code == 200


def test_malformed_response():
    with TestClient(create_app(Settings(), httpx.MockTransport(lambda request: httpx.Response(200, json={"unexpected": True})))) as client:
        assert client.get("/api/inference/models").status_code == 502


@pytest.mark.parametrize("url", ["http://example.com/v1", "ftp://localhost/v1", "https://user:password@example.com/v1", "https://example.com/v1?key=secret"])
def test_invalid_endpoint(url):
    with pytest.raises(ValueError):
        Settings(url)


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("REINSMITH_INFERENCE_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("REINSMITH_INFERENCE_API_KEY", "secret")
    settings = Settings.from_env()
    assert settings.inference_base_url == "https://example.com/v1"
    assert settings.inference_api_key == "secret"
    assert "secret" not in repr(settings)
