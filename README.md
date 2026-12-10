# Reinsmith

Local-first AI harness. Version 0.0.8 adds the model template workbench.

## Run

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

Run Reinsmith:

```sh
uv run uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open http://localhost:8000. The page independently checks the backend and discovers available inference models. The backend can run even if the inference server is offline. Stop with Ctrl+C.

## Inference telemetry

Chat responses link to their exact inspector trace through the X-Reinsmith-Trace-ID response header. The footer shows available generation throughput, backend duration and input/output token counts. Raw usage and native timings are preserved. Standard usage token counts take precedence; when missing, llama.cpp prompt_n + cache_n supplies the prompt count if both are present, and predicted_n supplies generated tokens. Evaluated and cached tokens are separately exposed. Engine time is prompt_ms + predicted_ms when both exist. Missing metrics remain unavailable, and generated tokens can include reasoning. The footer retains its displayed metrics even if the trace is later evicted; the Inspect link requires a retained trace. No extra inference calls are made.

## Harness inspector

The Inspector workspace captures chat inference requests in backend memory (up to 20 traces, evicting the oldest finished trace first). It records the upstream JSON body, SSE data payloads, normalized events, elapsed timings, HTTP status, finish reason and provider-reported usage/timings when present. No authorization headers are captured. Request bodies over 512 KiB are omitted; raw and normalized captures are each limited to 512 KiB and 5000 events per trace, with truncation indicated. No token counts are inferred; providers may omit usage. First output includes reasoning, whereas first answer text excludes reasoning. These are backend-observed durations, not GPU-only timing. Active traces are retained when clearing completed traces. Traces contain prompts and generated text, are shared across tabs, and disappear on normal backend restart. Keep Reinsmith local.

## Template workbench

Select a model in Chat, then open Model configuration. Retrieve the active template and compare native/configured prompts using optional llama.cpp /props and /apply-template endpoints. The API base must end in /v1; proxy prefixes are preserved. The preview renders a test message separately, not the exact inference prompt. Arguments may be silently ignored. Applied settings are scoped to model ID in browser memory and included in future chat requests, including existing conversations; Inspector captures the upstream request. Restore native removes overrides; reload discards settings. The active template is server-wide, assuming a single loaded model. No GGUF modification, raw template replacement or persistent profiles. Standard remote chat works without these optional endpoints.

## Chat

Use the sidebar to switch between Chat and Inference engine. Both views remain mounted, so switching views does not clear conversations or interrupt streaming. The sidebar reflects the latest backend and inference checks. The local launcher and diagnostics are in Inference engine.

Start a local model with the launcher or connect a compatible remote endpoint. Select a model in the Chat panel, enter a message and click Send (Enter sends; Shift+Enter adds a newline). Stop cancels the browser stream and closes the upstream connection; actual compute cancellation depends on the inference server. New chat clears the conversation. Successful user/assistant turns are held in browser memory and resent on each request; reload discards them. Reasoning is displayed separately and is not resent. Interrupted turns stay visible but are not included in future context. No Markdown rendering, persistence, tools, or context trimming yet. Remote servers must support OpenAI-compatible chat/completions SSE streaming. Chat is intended for loopback access only, just like the launcher.

## Local launcher

Use the launcher panel to discover GGUF models (including Hugging Face snapshot symlinks whose targets remain inside the model directory), select devices, context size and GPU layers, and start or stop llama-server. Defaults match the development desktop: Vulkan0,Vulkan1, context 16384, GPU layers 999, port 8081. The launcher uses a fixed executable and argument list, not a shell.

- REINSMITH_LLAMA_BINARY: defaults to ~/Software/llama.cpp/build/bin/llama-server.
- REINSMITH_MODELS_DIR: defaults to ~/AI/models.
- REINSMITH_LLAMA_DEVICES: defaults to Vulkan0,Vulkan1.

The launcher is available only with an unauthenticated http://127.0.0.1 inference base URL ending in /v1. Keep Reinsmith bound to loopback, with one worker and no auto-reload. It does not adopt or kill externally launched servers. Stop any existing terminal-managed server before starting one from the panel. Closing the browser does not stop the child; stopping Reinsmith normally does. Forced termination of Reinsmith may leave a child running. Process running does not imply model ready; the inference provider panel reports readiness separately. Logs are retained in memory (last 300 lines). Remote inference configuration is unchanged.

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

Remote providers must implement GET /models relative to the configured base URL, returning the OpenAI model list shape. RunPod native serverless job APIs are not implemented; they would need a separate adapter. GPU provisioning and remote model lifecycle management remain outside this increment.

The provider interface in backend/providers/base.py is independent of HTTP transport. The OpenAI-compatible implementation owns HTTP details. Browser code communicates only with Reinsmith. No cloud account is required.

## Tests

```sh
uv run pytest -v
```

Tests use simulated inference responses and do not require a running model server. For live model discovery:

```sh
curl http://127.0.0.1:8000/api/inference/models
```

## Per-request rendered prompt inspection (0.0.9)

Chat's Capture prompt checkbox (enabled initially) requests a separate /apply-template rendering before generation, using the same complete upstream chat payload. The Inspector's Rendered prompt tab displays the unescaped returned text, including all messages and template arguments. This is a reconstruction, not a capture from the inference kernel: dynamic template values, server changes, tokenization and context processing can differ. The diagnostic is bounded to five seconds and 512 KiB of retained text; an unavailable endpoint does not prevent chat. The diagnostic duration is separate from inference timing. Disable the checkbox to avoid the extra provider request (especially for remote providers). Traces are session-only. No extra model generation is performed.

## Native tool calling (0.0.10)

Enable Calculator in the chat toolbar to advertise the backend-owned calculator function via native OpenAI-style tools. Disabled by default. The provider assembles streamed tool calls by index, waits for a completed tool_calls finish and [DONE], validates IDs and limits, then the backend validates and executes only enabled registry entries. The calculator is a bounded AST interpreter for arithmetic, using exact rational numbers; no eval, shell, filesystem or network. Up to four calls per inference, 256 characters per expression, bounded AST and integer sizes. The Tools Inspector tab shows calls/results, and the rendered prompt uses the same definitions as inference. Tool results are displayed but not fed back to the model until the next milestone; tool turns are not appended to chat history. Ordinary chat omits tools when disabled. Native tool support depends on the model and inference provider.

## Agent execution loop (0.0.11)

Chat now opts into backend-managed runs. Each run can perform up to five inference calls and twelve local tool executions, forwarding native assistant tool-call messages and tool results to subsequent inference requests. Only the enabled registry tools execute. Stop cancels the stream and prevents subsequent inference; completed tool operations cannot be undone. Individual traces share a run ID and step number; Inspector groups steps and the chat footer aggregates token counts (summed across inference requests, not unique context tokens) and wall time. Run diagnostics are in memory, bounded and subject to eviction. The browser retains the user message and final answer only across subsequent turns; full tool history is retained within the current run, not across turns. The legacy single-step API remains available when agent_loop is omitted or false. Tool cards are collapsible. No new dependencies.

### Working state (v0.0.13)

Enable **Working state** in Chat to expose four native tools: `state_set(key, value)`, `state_get(key)`, `state_list()`, and `state_delete(key)`. Values are JSON. Keys are 1–128 letters, digits, dots, underscores or hyphens. The global store supports up to 128 keys (existing migrated entries are retained even above that limit) and each new value up to 16 KiB. No SQL is exposed to the model. Calculator and working state can be enabled independently.

Python's built-in sqlite3 stores state at `~/.local/share/reinsmith/state.sqlite3` by default; override with `REINSMITH_STATE_DB`. State is shared by all conversations, tabs and models using that database. New chat only clears the transcript. Writes commit immediately, even in interrupted turns. Tool results render as formatted JSON when structured.

On first state access after upgrade, an atomic one-time migration copies existing conversation entries into the reserved global namespace. For duplicate keys, the most recently updated value retains its name (ties are broken by conversation ID); other values receive unique .legacy suffixes. Original scoped rows remain archived, and subsequent deletes are not resurrected by migration. Older clients may still send conversation_id, but it is ignored. Working state is not automatically injected into prompts; models retrieve it via tools. This is a local single-user store, not an authentication boundary.
