# Reinsmith

Local-first AI harness. Version 0.0.2 introduces inference connectivity and model discovery.

## Run

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

Start an independent OpenAI-compatible inference server (such as llama.cpp) on port 8081, then run:

```sh
uv run uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open http://localhost:8000. The page independently checks the backend and discovers available inference models. The backend can run even if the inference server is offline. Stop with Ctrl+C.

## Inference configuration

Set environment variables before starting Reinsmith:

- REINSMITH_INFERENCE_BASE_URL: defaults to http://127.0.0.1:8081/v1; include the API path, not the models endpoint.
- REINSMITH_INFERENCE_API_KEY: optional bearer token, kept on the backend. Never commit credentials.

For a remote OpenAI-compatible server, including a GPU pod exposing such an API, configure its HTTPS API base URL. Plain HTTP is allowed only for loopback (including SSH tunnels). For authenticated endpoints, enter the key without recording it in shell history:

```sh
export REINSMITH_INFERENCE_BASE_URL=https://your-inference-host.example/v1
read -rs -p "Inference API key: " REINSMITH_INFERENCE_API_KEY; echo
export REINSMITH_INFERENCE_API_KEY
uv run uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Remote providers must implement GET /models relative to the configured base URL, returning the OpenAI model list shape. RunPod native serverless job APIs are not implemented; they would need a separate adapter. GPU provisioning, generation, and model lifecycle management remain outside this increment.

The provider interface in backend/providers/base.py is independent of HTTP transport. The OpenAI-compatible implementation owns HTTP details. Browser code communicates only with Reinsmith. No cloud account is required.

## Tests

```sh
uv run pytest -v
```

Tests use simulated inference responses and do not require a running model server. For live model discovery:

```sh
curl http://127.0.0.1:8000/api/inference/models
```
