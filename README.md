# Reinsmith

Local-first AI harness. Version 0.0.1 establishes the application shell only.

## Run on Linux

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```sh
uv run uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open http://localhost:8000. The page checks /api/health automatically.
Stop the server with Ctrl+C.

## Tests

```sh
uv run pytest
```

No model server, database, Node.js, or frontend build step is required yet.
