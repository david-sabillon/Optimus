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
    if (response.status === 403) {
      throw new Error("El servidor rechazó la solicitud (HTTP 403). Recarga la página e inténtalo de nuevo.");
    }
    if (!response.ok) {
      const data = response.headers.get("content-type")?.includes("application/json")
        ? await response.json() : null;
      throw new Error(data?.error || `No se pudo guardar el cambio (HTTP ${response.status}).`);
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

for (const row of document.querySelectorAll("[data-asset]")) {
  const statusForm = row.querySelector("[data-switch-form]");
  const directionForm = row.querySelector("[data-direction-form]");
  const toggle = statusForm.querySelector("button");
  const select = directionForm.elements.direccion;
  statusForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const enabled = statusForm.elements.status.value === "1";
    select.disabled = true;
    if (await save(statusForm, toggle)) {
      toggle.setAttribute("aria-checked", String(enabled));
      statusForm.elements.status.value = enabled ? "0" : "1";
      statusForm.querySelector(".switch-label").textContent = enabled ? "Encendido" : "Apagado";
    }
    select.disabled = toggle.getAttribute("aria-checked") !== "true";
  });

  let savedDirection = select.value;
  select.addEventListener("change", async () => {
    toggle.disabled = true;
    if (await save(directionForm, select)) {
      savedDirection = select.value;
    } else {
      select.value = savedDirection;
    }
    toggle.disabled = false;
  });

  const configLink = row.querySelector(".symbol");
  configLink.addEventListener("click", () => {
    document.getElementById(configLink.hash.slice(1)).open = true;
  });
}

for (const form of document.querySelectorAll("[data-settings-form]")) {
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    save(form, event.submitter || form.querySelector("button"));
  });
}
