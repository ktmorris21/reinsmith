const status = document.querySelector("#status");
const version = document.querySelector("#version");
const retry = document.querySelector("#retry");

async function checkHealth() {
  retry.disabled = true;
  status.dataset.state = "pending";
  status.textContent = "Checking connection…";
  version.textContent = "";
  try {
    const response = await fetch("/api/health", { cache: "no-store", signal: AbortSignal.timeout(5000) });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (data.status !== "ok") throw new Error("Unexpected health response");
    status.dataset.state = "ok";
    status.textContent = "Connected — backend is healthy.";
    version.textContent = `v${data.version}`;
  } catch (error) {
    status.dataset.state = "error";
    status.textContent = `Connection failed: ${error.message}`;
  } finally {
    retry.disabled = false;
  }
}

const inferenceStatus = document.querySelector("#inference-status");
const models = document.querySelector("#models");
const refreshModels = document.querySelector("#refresh-models");

async function checkInference() {
  if (refreshModels.disabled) return;
  refreshModels.disabled = true;
  inferenceStatus.dataset.state = "pending";
  inferenceStatus.textContent = "Checking connection…";
  models.replaceChildren();
  try {
    const response = await fetch("/api/inference/models", { cache: "no-store", signal: AbortSignal.timeout(30000) });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `HTTP ${response.status}`);
    inferenceStatus.dataset.state = "ok";
    inferenceStatus.textContent = data.length ? "Connected — available models:" : "Connected — no models reported.";
    setChatModels(data);
    for (const model of data) {
      const item = document.createElement("li");
      item.textContent = model.id;
      models.append(item);
    }
  } catch (error) {
    setChatModels([]);
    inferenceStatus.dataset.state = "error";
    inferenceStatus.textContent = `Connection failed: ${error.message}`;
  } finally {
    refreshModels.disabled = false;
  }
}

retry.addEventListener("click", checkHealth);
refreshModels.addEventListener("click", checkInference);
checkHealth();

const launchForm = document.querySelector("#launcher-form");
const launchModel = document.querySelector("#launch-model");
const launchDevices = document.querySelector("#launch-devices");
const launchStart = document.querySelector("#launch-start");
const launchStop = document.querySelector("#launch-stop");
const scanModels = document.querySelector("#scan-models");
const launchStatus = document.querySelector("#launcher-status");
const launchError = document.querySelector("#launcher-error");
let busy = false;
let lastState = null;
let initialized = false;
let polling = false;

async function launcherApi(path, body) {
  const response = await fetch("/api/launcher/" + path, body === undefined
    ? {cache: "no-store"}
    : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Launcher request failed");
  return data;
}

function updateControls() {
  const ready = lastState?.enabled && lastState?.binary_ready;
  launchStart.disabled = busy || !ready || lastState?.running || !launchModel.value;
  launchStop.disabled = busy || !lastState?.running;
  for (const input of launchForm.querySelectorAll("input, select")) {
    input.disabled = busy || !ready || lastState?.running;
  }
  scanModels.disabled = busy || !lastState?.enabled || lastState?.running;
}

async function scanLocalModels() {
  const previous = launchModel.value;
  const models = await launcherApi("models");
  launchModel.replaceChildren();
  for (const model of models) {
    const option = document.createElement("option");
    option.value = model.id;
    option.textContent = model.id;
    launchModel.append(option);
  }
  if (models.some(model => model.id === previous)) launchModel.value = previous;
  updateControls();
}

async function refreshLauncher() {
  if (polling || busy) return;
  polling = true;
  try {
    const state = await launcherApi("status");
    const transitioned = lastState && state.running !== lastState.running;
    lastState = state;
    if (!initialized) {
      launchDevices.value = state.default_devices;
      await scanLocalModels();
      initialized = true;
    }
    launchStatus.textContent = !state.enabled ? "Disabled for remote or authenticated inference."
      : !state.binary_ready ? "llama-server executable not found."
      : state.running ? `Process running (PID ${state.pid}) — check inference provider for readiness.`
      : state.exit_code !== null ? `Stopped (exit code ${state.exit_code}).` : "No managed server running.";
    document.querySelector("#launcher-directory").textContent = state.model_directory;
    document.querySelector("#launcher-command").textContent = JSON.stringify(state.command);
    const log = document.querySelector("#launcher-logs");
    const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 20;
    log.textContent = state.logs.join("\n");
    if (atBottom) log.scrollTop = log.scrollHeight;
    if (transitioned || (state.running && inferenceStatus.dataset.state !== "ok" && !refreshModels.disabled)) checkInference();
  } catch (error) {
    launchStatus.textContent = error.message;
    lastState = null;
  } finally {
    polling = false;
    updateControls();
  }
}

async function launchAction(path, body) {
  busy = true;
  launchError.textContent = "";
  updateControls();
  try {
    await launcherApi(path, body);
  } catch (error) {
    launchError.textContent = error.message;
  } finally {
    busy = false;
    await refreshLauncher();
  }
}

launchForm.addEventListener("submit", event => {
  event.preventDefault();
  launchAction("start", {
    model: launchModel.value, devices: launchDevices.value,
    context: Number(document.querySelector("#launch-context").value),
    gpu_layers: Number(document.querySelector("#launch-layers").value)
  });
});
launchStop.addEventListener("click", () => launchAction("stop", {}));
scanModels.addEventListener("click", () => scanLocalModels().catch(error => { launchError.textContent = error.message; }));
launchModel.addEventListener("change", updateControls);
refreshLauncher();
setInterval(refreshLauncher, 2000);

const chatForm = document.querySelector("#chat-form");
const chatModel = document.querySelector("#chat-model");
const chatPrompt = document.querySelector("#chat-prompt");
const chatSend = document.querySelector("#chat-send");
const chatStop = document.querySelector("#chat-stop");
const chatClear = document.querySelector("#chat-clear");
const chatTranscript = document.querySelector("#chat-transcript");
const chatStatus = document.querySelector("#chat-status");
let chatHistory = [];
let activeChat = null;
let availableModels = [];

function setChatModels(data) {
  availableModels = data;
  if (activeChat) return;
  const previous = chatModel.value;
  chatModel.replaceChildren();
  for (const model of data) {
    const option = document.createElement("option");
    option.value = model.id;
    option.textContent = model.id;
    chatModel.append(option);
  }
  if (data.some(model => model.id === previous)) chatModel.value = previous;
  updateChatControls();
}

function updateChatControls() {
  chatSend.disabled = Boolean(activeChat) || !chatModel.value || !chatPrompt.value.trim();
  chatStop.disabled = !activeChat;
  chatClear.disabled = Boolean(activeChat);
  chatModel.disabled = Boolean(activeChat);
  chatPrompt.disabled = Boolean(activeChat);
}

function addChatMessage(role, text = "") {
  const article = document.createElement("article");
  article.className = "chat-message " + role;
  const title = document.createElement("strong");
  title.textContent = role === "user" ? "You" : "Assistant";
  article.append(title);
  const content = document.createElement("div");
  content.className = "chat-content";
  content.textContent = text;
  article.append(content);
  chatTranscript.append(article);
  return {article, content};
}

function scrollChat() {
  chatTranscript.scrollTop = chatTranscript.scrollHeight;
}

async function sendChat() {
  const prompt = chatPrompt.value.trim();
  if (!prompt || !chatModel.value || activeChat) return;
  const controller = new AbortController();
  activeChat = controller;
  const userMessage = {role: "user", content: prompt};
  const messages = [...chatHistory, userMessage];
  const user = addChatMessage("user", prompt);
  const answer = addChatMessage("assistant");
  const details = document.createElement("details");
  details.open = true;
  details.hidden = true;
  const summary = document.createElement("summary");
  summary.textContent = "Model reasoning";
  const reasoning = document.createElement("div");
  reasoning.className = "chat-content";
  details.append(summary, reasoning);
  answer.article.insertBefore(details, answer.content);
  chatPrompt.value = "";
  chatStatus.textContent = "Generating…";
  updateChatControls();
  scrollChat();
  let reader;
  let traceId = null;
  let completed = false;
  let finishReason = null;
  try {
    const response = await fetch("/api/inference/chat", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({model: chatModel.value, messages}),
      signal: controller.signal
    });
    traceId = response.headers.get("X-Reinsmith-Trace-ID");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    if (!response.body) throw new Error("Streaming unavailable.");
    reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (!completed) {
      const {value, done} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream: true});
      let boundary;
      while ((boundary = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        if (!frame.startsWith("data: ")) continue;
        const event = JSON.parse(frame.slice(6));
        if (event.type === "reasoning") {
          details.hidden = false;
          reasoning.textContent += event.text;
        } else if (event.type === "content") {
          answer.content.textContent += event.text;
        } else if (event.type === "error") {
          throw new Error(event.text);
        } else if (event.type === "done") {
          completed = true;
          finishReason = event.finish_reason;
          break;
        }
        scrollChat();
      }
    }
    if (!completed) throw new Error("Stream ended before completion.");
    if (answer.content.textContent) {
      chatHistory.push(userMessage, {role: "assistant", content: answer.content.textContent});
      chatStatus.textContent = finishReason === "length" ? "Output limit reached." : "Ready.";
    } else {
      chatStatus.textContent = "No answer returned; prompt not added to context.";
      answer.article.classList.add("incomplete");
      user.article.classList.add("incomplete");
      chatPrompt.value = prompt;
    }
    details.open = false;
  } catch (error) {
    chatStatus.textContent = controller.signal.aborted ? "Stopped." : error.message;
    chatStatus.textContent += " Incomplete turn not added to context.";
    answer.article.classList.add("incomplete");
    user.article.classList.add("incomplete");
    chatPrompt.value = prompt;
  } finally {
    if (reader) await reader.cancel().catch(() => {});
    if (traceId) attachTelemetry(answer.article, traceId);
    activeChat = null;
    setChatModels(availableModels);
    updateChatControls();
    chatPrompt.focus();
    scrollChat();
  }
}

chatForm.addEventListener("submit", event => {
  event.preventDefault();
  sendChat();
});
chatPrompt.addEventListener("input", updateChatControls);
chatPrompt.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    sendChat();
  }
});
chatStop.addEventListener("click", () => activeChat?.abort());
chatClear.addEventListener("click", () => {
  chatHistory = [];
  chatTranscript.replaceChildren();
  chatPrompt.value = "";
  chatStatus.textContent = "New conversation.";
  updateChatControls();
});
chatModel.addEventListener("change", updateChatControls);
updateChatControls();
checkInference();

/* Presentation shell: views remain mounted so streaming and launcher polling continue. */
const viewButtons = document.querySelectorAll("[data-view]");
const viewConfig = {
  chat: {title: "Chat", eyebrow: "WORKSPACE", note: "Conversation · Session only"},
  inspector: {title: "Inspector", eyebrow: "HARNESS", note: "Inference requests & diagnostics"},
  engine: {title: "Inference engine", eyebrow: "SYSTEM", note: "Connection & process management"}
};
function showView(name) {
  if (!viewConfig[name]) return;
  for (const button of viewButtons) {
    if (button.dataset.view === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  for (const key of Object.keys(viewConfig)) document.querySelector("#view-" + key).hidden = key !== name;
  const config = viewConfig[name];
  document.querySelector("#view-title").textContent = config.title;
  document.querySelector("#view-eyebrow").textContent = config.eyebrow;
  document.querySelector("#view-note").textContent = config.note;
  if (name === "chat") scrollChat();
  if (name === "inspector") refreshInspector();
}
for (const button of viewButtons) button.addEventListener("click", () => showView(button.dataset.view));

function mirrorStatus(source, target) {
  const sync = () => {
    const state = source.dataset.state || "pending";
    target.dataset.state = state;
    target.querySelector("small").textContent = state === "ok" ? "Connected" : state === "error" ? "Offline" : "Checking";
    target.title = source.textContent;
  };
  new MutationObserver(sync).observe(source, {attributes: true, childList: true, characterData: true, subtree: true});
  sync();
}
mirrorStatus(status, document.querySelector("#sidebar-backend"));
mirrorStatus(inferenceStatus, document.querySelector("#sidebar-inference"));

const traceList = document.querySelector("#trace-list");
const traceBody = document.querySelector("#trace-body");
const traceMetrics = document.querySelector("#trace-metrics");
const traceStatus = document.querySelector("#trace-status");
let selectedTrace = null;
let traceTab = "request";
let traceData = null;
let traceBusy = false;
let requestedTrace = null;

function renderTrace() {
  const t = traceData;
  document.querySelector("#trace-heading").textContent = t ? t.model + " · " + t.state : "Send a message in Chat to capture a trace.";
  traceMetrics.replaceChildren();
  const ms = value => value == null ? "—" : (value / 1000).toFixed(2) + " s";
  if (t) {
    const metrics = [
      ["Total time", ms(t.duration_ms)], ["First output", ms(t.first_output_ms)],
      ["First answer text", ms(t.first_content_ms)], ["Prompt tokens", t.statistics?.prompt_tokens ?? "—"],
      ["Completion tokens", t.statistics?.completion_tokens ?? "—"], ["HTTP status", t.http_status ?? "—"],
      ["Evaluated prompt", t.statistics?.evaluated_prompt_tokens ?? "—"], ["Cached prompt", t.statistics?.cached_prompt_tokens ?? "—"],
      ["Generation speed", t.statistics?.generation_tokens_per_second == null ? "—" : t.statistics.generation_tokens_per_second.toFixed(2) + " t/s"],
      ["Prefill speed", t.statistics?.prompt_tokens_per_second == null ? "—" : t.statistics.prompt_tokens_per_second.toFixed(2) + " t/s"], ["Engine time", ms(t.statistics?.engine_ms)], ["Total tokens", t.statistics?.total_tokens ?? "—"]
    ];
    for (const [label, value] of metrics) {
      const item = document.createElement("div");
      const name = document.createElement("small");
      name.textContent = label;
      const number = document.createElement("strong");
      number.textContent = value;
      item.append(name, number);
      traceMetrics.append(item);
    }
  }
  let value = null;
  let note = "";
  if (t && traceTab === "request") {
    value = t.request;
    note = t.request_truncated ? "Request exceeds capture limit." : "Upstream JSON body; credentials and HTTP headers are not recorded.";
  } else if (t && traceTab === "raw") {
    value = t.raw;
    note = "Upstream SSE data payloads, with elapsed milliseconds." + (t.raw_truncated ? " Capture truncated." : "");
  } else if (t && traceTab === "normalized") {
    value = t.normalized;
    note = "Events emitted by the harness." + (t.normalized_truncated ? " Capture truncated." : "");
  } else if (t && traceTab === "stats") {
    value = {normalized: t.statistics, usage: t.usage, timings: t.timings, finish_reason: t.finish_reason, error: t.error, first_event_ms: t.first_event_ms, raw_count: t.raw_count, normalized_count: t.normalized_count};
    note = "Normalized counts use standard usage when available, otherwise native timing counters where sufficient. Raw provider values are preserved.";
  }
  document.querySelector("#trace-note").textContent = note;
  const text = value === null ? "" : JSON.stringify(value, null, 2);
  if (traceBody.textContent !== text) traceBody.textContent = text;
}

async function traceFetch(path = "", options = {}) {
  const response = await fetch("/api/inspector/traces" + path, {cache: "no-store", ...options});
  if (!response.ok) throw new Error("Inspector HTTP " + response.status);
  return response.json();
}

async function refreshInspector() {
  if (traceBusy) return;
  traceBusy = true;
  try {
    const traces = await traceFetch();
    if (requestedTrace) {
      const id = requestedTrace;
      requestedTrace = null;
      if (!traces.some(t => t.id === id)) {
        traceData = null;
        traceStatus.textContent = "Requested trace is no longer retained.";
        renderTrace();
        return;
      }
      selectedTrace = id;
    }
    if (!traces.some(t => t.id === selectedTrace)) selectedTrace = traces[0]?.id ?? null;
    const fragment = document.createDocumentFragment();
    for (const t of traces) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "trace-row";
      button.setAttribute("aria-pressed", String(t.id === selectedTrace));
      const title = document.createElement("strong");
      title.textContent = t.model;
      const detail = document.createElement("small");
      detail.textContent = new Date(t.started_at).toLocaleTimeString() + " · " + t.state;
      button.append(title, detail);
      button.addEventListener("click", () => { selectedTrace = t.id; refreshInspector(); });
      fragment.append(button);
    }
    traceList.replaceChildren(fragment);
    const id = selectedTrace;
    traceData = id ? await traceFetch("/" + encodeURIComponent(id)) : null;
    traceStatus.textContent = traces.length + " captured request(s)";
    renderTrace();
  } catch (error) {
    traceStatus.textContent = error.message;
  } finally {
    traceBusy = false;
    if (requestedTrace) refreshInspector();
  }
}
for (const button of document.querySelectorAll("[data-trace-tab]")) {
  button.addEventListener("click", () => {
    traceTab = button.dataset.traceTab;
    for (const other of document.querySelectorAll("[data-trace-tab]")) other.setAttribute("aria-pressed", String(other === button));
    renderTrace();
  });
}
document.querySelector("#trace-refresh").addEventListener("click", refreshInspector);
document.querySelector("#trace-clear").addEventListener("click", async () => {
  try { await traceFetch("", {method: "DELETE"}); selectedTrace = null; await refreshInspector(); }
  catch (error) { traceStatus.textContent = error.message; }
});
setInterval(() => {
  if (!document.querySelector("#view-inspector").hidden) refreshInspector();
}, 2000);

async function attachTelemetry(article, id) {
  const footer = document.createElement("footer");
  footer.className = "chat-telemetry";
  const metrics = document.createElement("span");
  metrics.textContent = "Loading statistics…";
  const inspect = document.createElement("button");
  inspect.type = "button";
  inspect.textContent = "Inspect";
  inspect.addEventListener("click", () => {
    requestedTrace = id;
    showView("inspector");
  });
  footer.append(metrics, inspect);
  article.append(footer);
  try {
    let trace;
    for (let attempt = 0; attempt < 10; attempt++) {
      trace = await traceFetch("/" + encodeURIComponent(id) + "/summary", {signal: AbortSignal.timeout(5000)});
      if (trace.duration_ms !== null) break;
      await new Promise(resolve => setTimeout(resolve, 250));
    }
    const s = trace.statistics || {};
    const parts = [];
    if (s.generation_tokens_per_second != null) parts.push(s.generation_tokens_per_second.toFixed(2) + " t/s");
    if (trace.duration_ms != null) parts.push((trace.duration_ms / 1000).toFixed(2) + " s total");
    if (s.prompt_tokens != null) parts.push(s.prompt_tokens.toLocaleString() + " input");
    else if (s.evaluated_prompt_tokens != null) parts.push(s.evaluated_prompt_tokens.toLocaleString() + " evaluated");
    if (s.completion_tokens != null) parts.push(s.completion_tokens.toLocaleString() + " generated");
    if (s.cached_prompt_tokens != null && s.cached_prompt_tokens > 0) parts.push(s.cached_prompt_tokens.toLocaleString() + " cached");
    if (trace.state !== "completed") parts.push(trace.state);
    metrics.textContent = parts.join(" · ") || "Statistics unavailable";
    metrics.title = "Provider-reported metrics; generated tokens may include reasoning. Total time is backend-observed.";
  } catch (error) {
    metrics.textContent = "Statistics unavailable";
    metrics.title = error.message;
  }
}
