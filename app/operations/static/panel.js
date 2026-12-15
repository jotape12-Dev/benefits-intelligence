"use strict";
const LABELS = {
  RECENT_ACTIVITY: "atividade recente", UNDER_VERIFICATION: "informação em verificação",
  INSUFFICIENT_DATA: "dados insuficientes", OPEN: "aberto", IN_REVIEW: "em revisão",
  CONFIRMED: "confirmado", DISMISSED: "descartado", RESOLVED: "resolvido",
  UP: "em alta", DOWN: "em queda", STABLE: "estável", UNKNOWN: "desconhecida",
  ALIMENTACAO: "alimentação", REFEICAO: "refeição",
};
const $ = (id) => document.getElementById(id);
const label = (value) => LABELS[value] || String(value);
let token = "";
let selected = null;

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

async function api(path, body) {
  const response = await fetch("/v1/ops/alerts" + path, {
    method: body ? "POST" : "GET",
    headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.message || "Falha na solicitação.");
    error.status = response.status;
    throw error;
  }
  return data;
}

async function list() {
  const { items } = await api("");
  const rows = items.map((alert) => {
    const row = document.createElement("tr");
    const name = element("th", alert.unitName);
    name.scope = "row";
    row.append(name);
    for (const value of [label(alert.category), label(alert.displayStatus), alert.sampleSize,
      label(alert.trend), new Date(alert.updatedAt).toLocaleString("pt-BR"), label(alert.state)]) {
      row.append(element("td", value));
    }
    const button = element("button", "Abrir");
    button.setAttribute("aria-label", "Abrir alerta de " + alert.unitName);
    button.addEventListener("click", () => run(() => open(alert.id)));
    const cell = document.createElement("td");
    cell.append(button);
    row.append(cell);
    return row;
  });
  $("queue").querySelector("tbody").replaceChildren(...rows);
  $("queue").hidden = false;
}

async function open(id) {
  show(await api("/" + encodeURIComponent(id)));
}

function show(alert) {
  selected = alert;
  $("detail-title").textContent = alert.unitName + " — " + alert.neighborhood;
  const e = alert.evidence;
  const value = (v) => (v === null || v === undefined ? "indisponível" : String(v));
  const pairs = [
    ["Fato observado", alert.observedFact],
    ["Hipótese sugerida", alert.suggestedHypothesis],
    ["Próxima verificação", alert.nextCheck],
    ["Janela", e.windowStartUtc + " a " + e.windowEndUtc],
    ["Observado / referência (" + e.metric + ")",
      value(e.observedValue) + " / " + value(e.referenceValue)],
    ["Amostra atual / de referência", alert.sampleSize + " / " + value(e.referenceSampleSize)],
    ["Cobertura dos dados", value(e.dataCoverageRatio)],
    ["Relatos agregados", value(e.reportCount)],
    ["Origem", e.source],
  ];
  $("facts").replaceChildren(...pairs.flatMap(([k, v]) => [element("dt", k), element("dd", v)]));
  $("history").replaceChildren(...alert.reviews.map((r) => element("li",
    new Date(r.at).toLocaleString("pt-BR") + ", " + r.operator + ": " + label(r.from_state) +
    " → " + label(r.state) + ". " + r.justification)));
  $("state").replaceChildren(...alert.allowedStates.map((s) => {
    const option = element("option", label(s));
    option.value = s;
    return option;
  }));
  $("detail").hidden = false;
  $("detail-title").focus();
}

async function run(action, done) {
  $("status").textContent = "Carregando…";
  try {
    await action();
    $("status").textContent = done || "";
  } catch (error) {
    if (error.status === 401) {
      token = "";
      $("queue").hidden = $("detail").hidden = true;
    }
    $("status").textContent = error.message;
  }
}

$("login").addEventListener("submit", (event) => {
  event.preventDefault();
  token = $("token").value;
  $("token").value = "";
  run(list, "Fila carregada.");
});

$("review").addEventListener("submit", (event) => {
  event.preventDefault();
  run(async () => {
    try {
      const updated = await api("/" + encodeURIComponent(selected.id) + "/reviews", {
        state: $("state").value, version: selected.version,
        justification: $("justification").value,
      });
      $("justification").value = "";
      await list();
      show(updated);
    } catch (error) {
      if (error.status === 409) {
        await list();
        await open(selected.id);
      }
      throw error;
    }
  }, "Revisão registrada.");
});
