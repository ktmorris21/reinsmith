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
