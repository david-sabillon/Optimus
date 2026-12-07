const feedback = document.querySelector("#feedback");
let feedbackTimeout;

function notify(message, error = false) {
  clearTimeout(feedbackTimeout);
  feedback.textContent = message;
  feedback.classList.toggle("error", error);
  feedbackTimeout = setTimeout(() => { feedback.textContent = ""; }, 4500);
}

async function save(form, submitter) {
  const values = new FormData(form);
  submitter.disabled = true;
  try {
    const response = await fetch(form.action, {
      method: "POST",
      body: values,
      headers: { Accept: "application/json" },
    });
    if (!response.ok) {
      const data = response.headers.get("content-type")?.includes("application/json")
        ? await response.json() : null;
      throw new Error(data?.error || `El servidor rechazó el guardado (HTTP ${response.status}).`);
    }
    notify("Cambios guardados");
    return true;
  } catch (error) {
    notify(error instanceof TypeError ? "No se pudo conectar con el panel." :
      (error instanceof SyntaxError ? "No se pudo guardar el cambio." : error.message), true);
    return false;
  } finally {
    submitter.disabled = false;
  }
}

const assetControls = new Map();
const assetFilters = document.querySelector(".asset-filters");
const emptyFilter = document.querySelector("#filter-empty");
const scannerStatus = document.querySelector("[data-scanner-url]");
const emptyFilterMessages = {
  active: "No hay activos encendidos.",
  pending: "No hay solicitudes de Operar ahora pendientes.",
  "ha-change": "No hay cambios de color HA 4H detectados.",
};
let selectedFilter = "all";

function applyAssetFilter() {
  let visible = 0;
  for (const controls of assetControls.values()) {
    if (controls.filter(selectedFilter)) visible++;
  }
  emptyFilter.hidden = selectedFilter === "all" || visible > 0;
  emptyFilter.textContent = emptyFilter.hidden ? "" : emptyFilterMessages[selectedFilter];
}

for (const row of document.querySelectorAll("[data-asset]")) {
  const scanBadge = row.querySelector("[data-ha-change]");
  const statusForm = row.querySelector("[data-switch-form]");
  const directionForm = row.querySelector("[data-direction-form]");
  const toggle = statusForm.querySelector("button");
  const select = directionForm.elements.direccion;
  const tradeForm = row.querySelector("[data-trade-form]");
  const tradeButton = tradeForm.querySelector("button");
  const tradeValue = tradeForm.elements.trade_now;
  const isEnabled = () => toggle.getAttribute("aria-checked") === "true";
  let version = 0;

  function showStatus(enabled) {
    toggle.setAttribute("aria-checked", String(enabled));
    statusForm.elements.status.value = enabled ? "0" : "1";
    statusForm.querySelector(".switch-label").textContent = enabled ? "Encendido" : "Apagado";
    select.disabled = tradeButton.disabled = !enabled;
  }

  function showTradeRequest(pending) {
    tradeValue.value = pending ? "false" : "true";
    tradeButton.setAttribute("aria-pressed", String(pending));
    tradeButton.textContent = pending ? "Cancelar solicitud" : "Operar ahora";
  }

  assetControls.set(row.dataset.asset, {
    version: () => version,
    filter(filter) {
      const filters = {
        all: true,
        active: isEnabled(),
        pending: isEnabled() && tradeButton.getAttribute("aria-pressed") === "true",
        "ha-change": !scanBadge.hidden,
      };
      const visible = filters[filter];
      row.hidden = !visible;
      return visible;
    },
    updateScan(changes) {
      const direction = changes[row.dataset.symbol];
      scanBadge.dataset.haChange = direction || "";
      scanBadge.textContent = direction ? `HA 4H ${direction}` : "";
      scanBadge.hidden = !direction;
    },
    update(state, previousVersion) {
      if (toggle.disabled || version !== previousVersion) return;
      showStatus(state.status === 1);
      showTradeRequest(state.status === 1 && state.trade_now);
    },
  });

  statusForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    version++;
    const enabled = statusForm.elements.status.value === "1";
    select.disabled = true;
    tradeButton.disabled = true;
    if (await save(statusForm, toggle)) {
      showStatus(enabled);
      if (!enabled) showTradeRequest(false);
    }
    select.disabled = tradeButton.disabled = !isEnabled();
    applyAssetFilter();
  });

  let savedDirection = select.value;
  select.addEventListener("change", async () => {
    toggle.disabled = true;
    tradeButton.disabled = true;
    if (await save(directionForm, select)) {
      savedDirection = select.value;
    } else {
      select.value = savedDirection;
    }
    toggle.disabled = false;
    tradeButton.disabled = !isEnabled();
  });

  tradeForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    version++;
    const pending = tradeValue.value === "true";
    toggle.disabled = select.disabled = true;
    if (await save(tradeForm, tradeButton)) showTradeRequest(pending);
    toggle.disabled = select.disabled = false;
    applyAssetFilter();
  });

  const configLink = row.querySelector(".symbol");
  configLink.addEventListener("click", () => {
    document.getElementById(configLink.hash.slice(1)).open = true;
  });
}

if (assetControls.size) {
  assetFilters.hidden = false;
  const filterButtons = assetFilters.querySelectorAll("[data-asset-filter]");
  for (const button of filterButtons) {
    button.addEventListener("click", () => {
      selectedFilter = button.dataset.assetFilter;
      for (const option of filterButtons) {
        option.setAttribute("aria-pressed", String(option === button));
      }
      applyAssetFilter();
    });
  }
}

setInterval(async () => {
  if (!assetControls.size || document.hidden) return;
  const versions = new Map(Array.from(assetControls, ([asset, controls]) => [asset, controls.version()]));
  try {
    const response = await fetch(document.querySelector("[data-trade-requests]").dataset.tradeRequests);
    if (!response.ok) return;
    const states = await response.json();
    for (const [asset, controls] of assetControls) {
      if (states[asset]) controls.update(states[asset], versions.get(asset));
    }
    applyAssetFilter();
  } catch {
    // Keep the last confirmed state until the panel responds again.
  }
}, 15000);

async function refreshScanner() {
  try {
    if (document.hidden) return;
    const response = await fetch(scannerStatus.dataset.scannerUrl);
    if (!response.ok) return;
    const scan = await response.json();
    scannerStatus.textContent = scan.message;
    for (const controls of assetControls.values()) controls.updateScan(scan.changes);
    applyAssetFilter();
  } catch {
    // Keep the last confirmed state while the panel is unreachable.
  } finally {
    setTimeout(refreshScanner, 15000);
  }
}

setTimeout(refreshScanner, 15000);

for (const form of document.querySelectorAll("[data-settings-form]")) {
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    save(form, event.submitter || form.querySelector("button"));
  });
}
