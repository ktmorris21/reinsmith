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

retry.addEventListener("click", checkHealth);
checkHealth();
