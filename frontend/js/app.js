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
    for (const model of data) {
      const item = document.createElement("li");
      item.textContent = model.id;
      models.append(item);
    }
  } catch (error) {
    inferenceStatus.dataset.state = "error";
    inferenceStatus.textContent = `Connection failed: ${error.message}`;
  } finally {
    refreshModels.disabled = false;
  }
}

retry.addEventListener("click", checkHealth);
refreshModels.addEventListener("click", checkInference);
checkHealth();
checkInference();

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
