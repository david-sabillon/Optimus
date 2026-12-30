const feedback = document.querySelector("#feedback");
let feedbackTimeout;

function notify(message, error = false) {
  clearTimeout(feedbackTimeout);
  feedback.textContent = message;
  feedback.classList.toggle("error", error);
  feedbackTimeout = setTimeout(() => { feedback.textContent = ""; }, 4500);
}

async function panelFetch(url, options) {
  const response = await fetch(url, options);
  if (response.redirected) {
    location.replace("/");
    throw new Error("Sesión caducada.");
  }
  return response;
}

async function save(form, submitter) {
  const values = new FormData(form);
  submitter.disabled = true;
  try {
    const response = await panelFetch(form.action, {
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
const charts = new Map();
const assetFilters = document.querySelector(".asset-filters");
const emptyFilter = document.querySelector("#filter-empty");
const scannerStatus = document.querySelector("[data-scanner-url]");
const assetList = document.querySelector("[data-trade-requests]");
const marketPanel = document.querySelector("#market");
const marketHistory = document.querySelector("#market-history");
const historyPanel = document.querySelector("#history");
const previousPage = document.querySelector("#previous-page");
const nextPage = document.querySelector("#next-page");
let page = 1;
let scanVersion = 0;
const emptyFilterMessages = {
  active: "No hay activos encendidos.",
  pending: "No hay señales a,b,c activas.",
  sprint: "No hay patrones a,b en espera de una vela contraria.",
};
let selectedFilter = "all";

function applyAssetFilter() {
  historyPanel.hidden = selectedFilter !== "history";
  marketPanel.hidden = selectedFilter !== "market";
  marketHistory.hidden = selectedFilter !== "market-history";
  assetList.hidden = !historyPanel.hidden || !marketPanel.hidden || !marketHistory.hidden;
  if (assetList.hidden) return;
  let visible = 0;
  for (const controls of assetControls.values()) {
    if (controls.filter(selectedFilter)) visible++;
  }
  emptyFilter.hidden = selectedFilter === "all" || visible > 0;
  emptyFilter.textContent = emptyFilter.hidden ? "" : emptyFilterMessages[selectedFilter];
}

for (const row of document.querySelectorAll("[data-asset]")) {
  const scanBadge = row.querySelector("[data-phase]");
  const statusForm = row.querySelector("[data-switch-form]");
  const directionForm = row.querySelector("[data-direction-form]");
  const toggle = statusForm.querySelector("button");
  const select = directionForm.elements.direccion;
  const tradeForm = row.querySelector("[data-trade-form]");
  const tradeButton = tradeForm.querySelector("button");
  const isEnabled = () => toggle.getAttribute("aria-checked") === "true";
  let version = 0;

  function showStatus(enabled) {
    toggle.setAttribute("aria-checked", String(enabled));
    statusForm.elements.status.value = enabled ? "0" : "1";
    statusForm.querySelector(".switch-label").textContent = enabled ? "Encendido" : "Apagado";
    select.disabled = tradeButton.disabled = !enabled;
  }

  assetControls.set(row.dataset.asset, {
    version: () => version,
    filter(filter) {
      const filters = {
        all: true,
        active: isEnabled(),
        pending: ["live", "closed"].includes(scanBadge.dataset.phase),
        sprint: scanBadge.dataset.phase === "watch",
      };
      const visible = filters[filter];
      row.hidden = !visible;
      return visible;
    },
    updateScan(signals) {
      const signal = signals[row.dataset.symbol];
      scanBadge.dataset.phase = signal?.phase || "";
      scanBadge.dataset.direction = signal?.direction || "";
      scanBadge.textContent = signal?.label || "";
      scanBadge.hidden = !signal;
    },
    update(state, previousVersion) {
      if (toggle.disabled || version !== previousVersion) return;
      showStatus(state.status === 1);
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
    if (!isEnabled() || tradeButton.disabled) return;
    toggle.disabled = select.disabled = tradeButton.disabled = true;
    tradeButton.textContent = "Procesando…";
    try {
      const values = new FormData(tradeForm);
      values.set("direccion", savedDirection);
      const response = await panelFetch(tradeForm.action, {
        method: "POST",
        body: values,
        headers: { Accept: "application/json" },
      });
      const result = await response.json();
      if (response.ok && result.accepted) {
        showStatus(false);
        notify(`${row.dataset.symbol} · Orden aceptada por Bybit`);
      } else {
        notify(result.error || "Entrada sin confirmar. Comprueba Bybit antes de repetir.", true);
      }
    } catch {
      notify("Entrada sin confirmar. Comprueba Bybit antes de repetir.", true);
    } finally {
      version++;
      toggle.disabled = false;
      select.disabled = tradeButton.disabled = !isEnabled();
      tradeButton.textContent = "Operar ahora";
      applyAssetFilter();
    }
  });

  charts.set(row.dataset.symbol, row.querySelector(".symbol"));
  const configLink = row.querySelector("a.config-link");
  configLink?.addEventListener("click", () => {
    document.getElementById(configLink.hash.slice(1)).open = true;
  });
}

{
  assetFilters.hidden = false;
  const filterButtons = assetFilters.querySelectorAll("[data-asset-filter]");
  for (const button of filterButtons) {
    button.addEventListener("click", () => {
      selectedFilter = button.dataset.assetFilter;
      if (selectedFilter === "history") {
        page = 1;
        refreshScanner();
      }
      for (const option of filterButtons) {
        option.setAttribute("aria-pressed", String(option === button));
      }
      applyAssetFilter();
    });
  }
}

document.querySelectorAll("[data-show-asset]").forEach(link => {
  link.addEventListener("click", () => assetFilters.querySelector('[data-asset-filter="all"]').click());
});
marketPanel.querySelector('a[href="#market-settings"]').addEventListener("click", () => {
  document.querySelector("#market-settings").open = true;
});

const restoredFilter = sessionStorage.getItem("optimus-filter");
sessionStorage.removeItem("optimus-filter");
const startFilter = restoredFilter || (location.hash === "#market-history" ? "market-history" : "all");
for (const button of assetFilters.querySelectorAll("[data-asset-filter]")) {
  if (button.dataset.assetFilter === startFilter) button.click();
}

const dirtyForms = new Set();
setInterval(async () => {
  if (document.hidden) return;
  const versions = new Map(Array.from(assetControls, ([asset, controls]) => [asset, controls.version()]));
  try {
    const response = await panelFetch(document.querySelector("[data-trade-requests]").dataset.tradeRequests);
    if (!response.ok) return;
    const run = response.headers.get("X-Market-Run");
    if (run && run !== assetList.dataset.marketRun && !dirtyForms.size &&
        !document.querySelector("form :focus, button[type=submit]:disabled:not(.trade-button)")) {
      sessionStorage.setItem("optimus-filter", selectedFilter);
      location.reload();
      return;
    }
    const states = await response.json();
    for (const [asset, controls] of assetControls) {
      if (states[asset]) controls.update(states[asset], versions.get(asset));
    }
    applyAssetFilter();
  } catch {
    // Keep the last confirmed state until the panel responds again.
  }
}, 15000);

function renderHistory(scan) {
  const events = document.querySelector("#history-events");
  events.replaceChildren();
  for (const event of scan.history) {
    const row = document.createElement("div");
    row.className = "asset-row history-row";
    const chart = charts.get(event.symbol);
    const symbol = document.createElement("span");
    symbol.append(chart ? chart.cloneNode(true) : event.symbol);
    row.append(symbol);
    for (const value of [event.date, event.kind, event.direction]) {
      const cell = document.createElement("span");
      cell.textContent = value;
      row.append(cell);
    }
    events.append(row);
  }
  const empty = document.querySelector("#history-empty");
  empty.hidden = scan.history.length > 0;
  empty.textContent = "No hay señales registradas.";
  previousPage.disabled = page === 1;
  nextPage.disabled = !scan.more;
  document.querySelector("#page-number").textContent = `Página ${page}`;
}

previousPage.addEventListener("click", () => { page--; refreshScanner(); });
nextPage.addEventListener("click", () => { page++; refreshScanner(); });

async function refreshScanner() {
  if (document.hidden) return;
  const version = ++scanVersion;
  const history = selectedFilter === "history";
  try {
    const url = new URL(scannerStatus.dataset.scannerUrl, location.href);
    if (history) url.searchParams.set("page", page);
    const response = await panelFetch(url);
    if (!response.ok) throw new Error();
    const scan = await response.json();
    if (version !== scanVersion) return;
    scannerStatus.textContent = scan.message;
    for (const controls of assetControls.values()) controls.updateScan(scan.signals);
    if (history) renderHistory(scan);
    applyAssetFilter();
  } catch {
    scannerStatus.textContent = "No se pudo actualizar el seguimiento Sprint.";
  }
}

setInterval(refreshScanner, 15000);

for (const form of document.querySelectorAll("[data-settings-form]")) {
  form.addEventListener("input", () => dirtyForms.add(form));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (await save(form, event.submitter || form.querySelector("button"))) {
      dirtyForms.delete(form);
      if (form.closest("#market-settings") && !dirtyForms.size) {
        sessionStorage.setItem("optimus-filter", "market");
        location.reload();
      }
    }
  });
}
