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
function newConversationId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
}
// Keep the scope across reloads in this tab; New chat rotates it.
let conversationId = sessionStorage.getItem('reinsmith-conversation-id');
if (!/^[0-9a-f]{32}$/.test(conversationId || '')) {
  conversationId = newConversationId();
  sessionStorage.setItem('reinsmith-conversation-id', conversationId);
}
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
  syncTemplateModel();
}

function updateChatControls() {
  chatSend.disabled = Boolean(activeChat) || !chatModel.value || !chatPrompt.value.trim();
  chatStop.disabled = !activeChat;
  chatClear.disabled = Boolean(activeChat);
  chatModel.disabled = Boolean(activeChat);
  document.querySelector("#enable-calculator").disabled = Boolean(activeChat);
  document.querySelector("#enable-state").disabled = Boolean(activeChat);
  document.querySelector("#capture-rendered-prompt").disabled = Boolean(activeChat);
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
  const config = modelConfigurations.get(chatModel.value);
  const messages = [...(config?.instructions ? [{role: "system", content: config.instructions}] : []), ...chatHistory, userMessage];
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
  let runId = null;
  let runSummary = null;
  let stepCount = 0;
  const toolCards = new Map();
  try {
    const response = await fetch("/api/inference/chat", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({model: chatModel.value, messages, agent_loop: true, capture_rendered_prompt: document.querySelector("#capture-rendered-prompt").checked, conversation_id: conversationId, enabled_tools: [...(document.querySelector("#enable-calculator").checked ? ["calculator"] : []), ...(document.querySelector("#enable-state").checked ? ["state_set", "state_get", "state_list", "state_delete"] : [])], ...(config && Object.keys(config.kwargs).length ? {chat_template_kwargs: config.kwargs} : {})}),
      signal: controller.signal
    });
    traceId = response.headers.get("X-Reinsmith-Trace-ID");
    runId = response.headers.get("X-Reinsmith-Run-ID");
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
        if (event.type === "step") {
          stepCount++;
          traceId = event.step.trace_id;
          if (stepCount > 1) {
            answer.content.textContent = "";
            if (reasoning.textContent) reasoning.textContent += "\n\n— Inference " + stepCount + " —\n";
          }
          chatStatus.textContent = "Generating · step " + stepCount;
        } else if (event.type === "reasoning") {
          details.hidden = false;
          reasoning.textContent += event.text;
        } else if (event.type === "content") {
          answer.content.textContent += event.text;
        } else if (event.type === "tool_call" || event.type === "tool_result") {
          renderToolActivity(answer, event, toolCards);
          chatStatus.textContent = event.type === "tool_call" ? "Executing tool…" : "Tool returned; continuing…";
        } else if (event.type === "error") {
          runSummary = event.run || runSummary;
          throw new Error(event.text);
        } else if (event.type === "done") {
          completed = true;
          finishReason = event.finish_reason;
          runSummary = event.run || runSummary;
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
    if (runId && stepCount > 1) attachRunTelemetry(answer.article, runId, runSummary, traceId);
    else if (traceId) attachTelemetry(answer.article, traceId);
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
  conversationId = newConversationId();
  sessionStorage.setItem('reinsmith-conversation-id', conversationId);
  chatTranscript.replaceChildren();
  chatPrompt.value = "";
  chatStatus.textContent = "New conversation.";
  updateChatControls();
});
chatModel.addEventListener("change", () => { updateChatControls(); syncTemplateModel(); });
updateChatControls();
checkInference();

/* Presentation shell: views remain mounted so streaming and launcher polling continue. */
const viewButtons = document.querySelectorAll("[data-view]");
const viewConfig = {
  chat: {title: "Chat", eyebrow: "WORKSPACE", note: "Conversation · Session only"},
  inspector: {title: "Inspector", eyebrow: "HARNESS", note: "Inference requests & diagnostics"},
  templates: {title: "Model configuration", eyebrow: "HARNESS", note: "Template workbench"},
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
  if (name === "templates") syncTemplateModel();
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
  } else if (t && traceTab === "prompt") {
    value = t.rendered_prompt;
    const capture = t.prompt_capture_state;
    note = capture === "reconstructed" ? "Reconstructed by the provider before inference using the full upstream request. Not an engine-attested token sequence. Rendering: " + t.prompt_capture_ms + " ms (excluded from inference timing)." : capture === "disabled" ? "Prompt capture was disabled for this request." : capture === "rendering" ? "Rendering prompt…" : "Prompt capture " + capture + (t.prompt_capture_error ? ": " + t.prompt_capture_error : ".");
  } else if (t && traceTab === "raw") {
    value = t.raw;
    note = "Upstream SSE data payloads, with elapsed milliseconds." + (t.raw_truncated ? " Capture truncated." : "");
  } else if (t && traceTab === "normalized") {
    value = t.normalized;
    note = "Events emitted by the harness." + (t.normalized_truncated ? " Capture truncated." : "");
  } else if (t && traceTab === "tools") {
    value = t.tool_events || [];
    note = "Validated native tool calls and local execution results. No automatic follow-up inference in this version.";
  } else if (t && traceTab === "stats") {
    value = {normalized: t.statistics, usage: t.usage, timings: t.timings, finish_reason: t.finish_reason, error: t.error, first_event_ms: t.first_event_ms, raw_count: t.raw_count, normalized_count: t.normalized_count};
    note = "Normalized counts use standard usage when available, otherwise native timing counters where sufficient. Raw provider values are preserved.";
  }
  document.querySelector("#trace-note").textContent = note;
  const text = value == null ? "" : traceTab === "prompt" ? value : JSON.stringify(value, null, 2);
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
      detail.textContent = new Date(t.started_at).toLocaleTimeString() + " · " + t.state + (t.step_index ? " · step " + t.step_index : "");
      button.append(title, detail);
      button.addEventListener("click", () => { selectedTrace = t.id; refreshInspector(); });
      fragment.append(button);
    }
    traceList.replaceChildren(fragment);
    const id = selectedTrace;
    traceData = id ? await traceFetch("/" + encodeURIComponent(id)) : null;
    traceStatus.textContent = traces.length + " captured request(s)";
    renderTrace();
    await renderRunGroup(traceData);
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

const modelConfigurations = new Map();
const templateInstructions = document.querySelector("#template-instructions");
const templateKwargs = document.querySelector("#template-kwargs");
const templateTest = document.querySelector("#template-test");
const templateStatus = document.querySelector("#template-status");
const templateApply = document.querySelector("#template-apply");
let templateModel = null;
let verifiedDraft = null;
let templateBusy = false;
let templateEpoch = 0;

function invalidateDraft() {
  verifiedDraft = null;
  templateApply.disabled = true;
  templateEpoch++;
}
function syncTemplateModel() {
  const model = chatModel.value;
  document.querySelector("#chat-config-label").textContent = modelConfigurations.has(model) ? "Custom configuration active" : "Native configuration";
  if (templateModel === model) return;
  templateModel = model;
  invalidateDraft();
  const config = modelConfigurations.get(model);
  templateInstructions.value = config?.instructions || "";
  templateKwargs.value = JSON.stringify(config?.kwargs || {}, null, 2);
  document.querySelector("#template-model").textContent = model || "Select an available model in Chat.";
  for (const id of ["template-source", "template-fingerprint", "template-native", "template-rendered"]) document.querySelector("#" + id).textContent = "";
  templateStatus.textContent = "Retrieve the active template or render a comparison.";
}
async function templateApi(path, payload) {
  const response = await fetch("/api/templates/" + path, {
    cache: "no-store", signal: AbortSignal.timeout(30000),
    ...(payload ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)} : {})
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Template request failed: HTTP " + response.status);
  return data;
}
function readDraft() {
  const kwargs = JSON.parse(templateKwargs.value);
  if (!kwargs || typeof kwargs !== "object" || Array.isArray(kwargs)) throw new Error("Template arguments must be a JSON object.");
  return {instructions: templateInstructions.value.trim(), kwargs};
}
for (const el of [templateInstructions, templateKwargs, templateTest]) el.addEventListener("input", () => {
  invalidateDraft();
  templateStatus.textContent = "Draft changed; render a new comparison before applying.";
});
document.querySelector("#template-load").addEventListener("click", async () => {
  if (templateBusy || !templateModel) return;
  templateBusy = true;
  const epoch = templateEpoch;
  try {
    templateStatus.textContent = "Retrieving active template…";
    const result = await templateApi("active");
    if (epoch !== templateEpoch) return;
    document.querySelector("#template-source").textContent = result.source;
    document.querySelector("#template-fingerprint").textContent = "SHA-256: " + result.fingerprint;
    templateStatus.textContent = "Active template retrieved.";
  } catch (error) { if (epoch === templateEpoch) templateStatus.textContent = error.message; }
  finally { templateBusy = false; }
});
document.querySelector("#template-preview").addEventListener("click", async () => {
  if (templateBusy || !templateModel) return;
  invalidateDraft();
  const epoch = templateEpoch;
  templateBusy = true;
  try {
    const draft = readDraft();
    const text = templateTest.value.trim();
    if (!text) throw new Error("Enter a test message.");
    const messages = [{role:"user", content:text}];
    const model = templateModel;
    templateStatus.textContent = "Rendering native and configured prompts…";
    const native = await templateApi("preview", {model, messages});
    const configured = await templateApi("preview", {model, messages: [...(draft.instructions ? [{role:"system",content:draft.instructions}] : []), ...messages], chat_template_kwargs:draft.kwargs});
    if (epoch !== templateEpoch) return;
    document.querySelector("#template-native").textContent = native.prompt;
    document.querySelector("#template-rendered").textContent = configured.prompt;
    verifiedDraft = {model, ...draft};
    templateApply.disabled = false;
    templateStatus.textContent = native.prompt === configured.prompt ? "Rendered prompts are identical. Arguments may be ignored or match defaults." : "Rendered prompts differ. Review before applying.";
  } catch (error) { if (epoch === templateEpoch) templateStatus.textContent = error.message; }
  finally { templateBusy = false; }
});
templateApply.addEventListener("click", () => {
  if (!verifiedDraft || verifiedDraft.model !== templateModel || activeChat) {
    templateStatus.textContent = "Finish generation and render the current draft first.";
    return;
  }
  const {model, instructions, kwargs} = verifiedDraft;
  if (instructions || Object.keys(kwargs).length) modelConfigurations.set(model, {instructions, kwargs});
  else modelConfigurations.delete(model);
  syncTemplateModel();
  templateStatus.textContent = "Applied to subsequent chat requests for this model (browser session only).";
});
document.querySelector("#template-reset").addEventListener("click", () => {
  if (activeChat) { templateStatus.textContent = "Finish generation first."; return; }
  modelConfigurations.delete(templateModel);
  templateModel = null;
  syncTemplateModel();
  templateStatus.textContent = "Native configuration restored.";
});
syncTemplateModel();

function renderToolActivity(answer, event, cards) {
  const call = event.tool_call || event.tool_result;
  let card = cards.get(call.id);
  if (!card) {
    const panel = document.createElement("details");
    panel.className = "tool-activity";
    const summary = document.createElement("summary");
    const body = document.createElement("pre");
    panel.append(summary, body);
    answer.article.insertBefore(panel, answer.content);
    card = {summary, body};
    cards.set(call.id, card);
  }
  if (event.type === "tool_call") {
    card.summary.textContent = "Calling " + call.name + "…";
    card.body.textContent = call.arguments;
  } else {
    card.summary.textContent = (call.status === "ok" ? "Used " : "Tool error · ") + call.name + " · " + call.duration_ms + " ms";
    card.body.textContent = "Arguments: " + call.arguments + "\n" + (call.status === "ok" ? "Result: " + call.result : "Error: " + call.error);
  }
}
async function getRun(id) {
  const response = await fetch("/api/inspector/runs/" + encodeURIComponent(id), {cache:"no-store", signal:AbortSignal.timeout(5000)});
  if (!response.ok) throw new Error("Run not retained.");
  return response.json();
}
async function renderRunGroup(trace) {
  const group = document.querySelector("#run-group");
  group.hidden = true;
  group.replaceChildren();
  if (!trace?.run_id) return;
  try {
    const run = await getRun(trace.run_id);
    if (traceData?.id !== trace.id) return;
    const heading = document.createElement("p");
    heading.textContent = "Run · " + run.state + " · " + run.inference_calls + " inference(s) · " + run.tool_calls + " tool call(s)";
    group.append(heading);
    for (const step of run.steps) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Step " + step.step;
      button.setAttribute("aria-pressed", String(step.id === trace.id));
      button.addEventListener("click", () => { requestedTrace = step.id; refreshInspector(); });
      group.append(button);
    }
    group.hidden = false;
  } catch {}
}
async function attachRunTelemetry(article, id, summary, traceId) {
  const footer = document.createElement("footer");
  footer.className = "chat-telemetry";
  const metrics = document.createElement("span");
  const inspect = document.createElement("button");
  inspect.type = "button";
  inspect.textContent = "Inspect run";
  inspect.addEventListener("click", () => { requestedTrace = traceId; showView("inspector"); });
  footer.append(metrics, inspect);
  article.append(footer);
  try {
    const run = summary || await getRun(id);
    const parts = [run.inference_calls + " inference calls", run.tool_calls + " tool calls"];
    if (run.duration_ms != null) parts.push((run.duration_ms / 1000).toFixed(2) + " s run");
    if (run.prompt_tokens != null) parts.push(run.prompt_tokens.toLocaleString() + " input (sum)");
    if (run.completion_tokens != null) parts.push(run.completion_tokens.toLocaleString() + " generated");
    metrics.textContent = parts.join(" · ");
  } catch { metrics.textContent = "Run statistics unavailable"; }
}
