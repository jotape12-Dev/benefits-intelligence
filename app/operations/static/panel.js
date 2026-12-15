"use strict";
const LABELS = {
  RECENT_ACTIVITY: "atividade recente", UNDER_VERIFICATION: "informação em verificação",
  INSUFFICIENT_DATA: "dados insuficientes", OPEN: "aberto", IN_REVIEW: "em revisão",
  CONFIRMED: "confirmado", DISMISSED: "descartado", RESOLVED: "resolvido",
  UP: "em alta", DOWN: "em queda", STABLE: "estável", UNKNOWN: "desconhecida",
  TECHNICAL_FAILURE_RATE: "falhas técnicas", CATEGORY_MISMATCH: "categoria",
  ACTIVITY_DROP: "queda de atividade", REPORT_CLUSTER: "relatos agrupados",
  DATA_COVERAGE: "cobertura", RATE: "taxa", COUNT: "contagem",
  ALIMENTACAO: "alimentação", REFEICAO: "refeição",
};
const $ = (id) => document.getElementById(id);
const label = (value) => LABELS[value] || String(value);
$("back").addEventListener("click", () => {
  const button = document.querySelector(`button[data-id="${selected.id}"]`);
  $("detail").hidden = true;
  button?.focus();
});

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
  const rows = {queue: [], info: []};
  const zone = {timeZone: "America/Sao_Paulo"};
  for (const alert of items) {
    const actionable = alert.allowedStates.length > 0;
    const row = document.createElement("tr");
    const name = element("th", alert.unitName);
    name.scope = "row";
    row.append(name);
    for (const value of [label(alert.category), label(alert.signal), label(alert.displayStatus), alert.sampleSize,
      label(alert.trend), new Date(alert.evidence.windowStartUtc).toLocaleDateString("pt-BR", zone),
      new Date(alert.updatedAt).toLocaleString("pt-BR", zone),
      actionable ? label(alert.state) : (alert.evidence.personalDeclines ?? "indisponível")]) {
      row.append(element("td", value));
    }
    const button = element("button", "Abrir");
    button.dataset.id = alert.id;
    button.setAttribute("aria-label", ["Abrir", alert.unitName, label(alert.signal),
      alert.evidence.windowStartUtc].join(" "));
    button.addEventListener("click", () => run(() => openAlert(alert.id)));
    const cell = document.createElement("td");
    cell.append(button);
    row.append(cell);
    rows[actionable ? "queue" : "info"].push(row);
  }
  for (const [id, entries] of Object.entries(rows)) {
    $(id).querySelector("tbody").replaceChildren(...entries);
    $(id).hidden = entries.length === 0;
  }
}

async function openAlert(id) {
  show(await api("/" + encodeURIComponent(id)));
}

function show(alert) {
  if (selected?.id !== alert.id) $("justification").value = "";
  selected = alert;
  $("detail-title").textContent = alert.unitName + " — " + alert.neighborhood;
  const e = alert.evidence;
  const value = (v) => (v === null || v === undefined ? "indisponível" : String(v));
  const pairs = [
    ["Identificador", alert.id],
    ["Unidade", alert.merchantId],
    ["Primeiro registro", alert.firstDetectedAt],
    ["Situação", label(alert.displayStatus)],
    ["Sinal", label(alert.signal)],
    ["Fato observado", alert.observedFact],
    ["Hipótese sugerida", alert.suggestedHypothesis],
    ["Próxima verificação", alert.nextCheck],
    ["Janela", e.windowStartUtc + " a " + e.windowEndUtc],
    ["Observado / referência (" + label(e.metric) + ")",
      value(e.observedValue) + " / " + value(e.referenceValue)],
    ["Amostra atual / de referência", alert.sampleSize + " / " + value(e.referenceSampleSize)],
    ["Cobertura dos dados", value(e.dataCoverageRatio)],
    ["Falhas técnicas confirmadas", value(e.confirmedTechnicalFailures)],
    ["Recusas pessoais fora da taxa técnica", value(e.personalDeclines)],
    ["Recusas por categoria", value(e.categoryDeclines)],
    ["Relatos distintos", value(e.reportCount)],
    ["Origem", e.source + " · " + alert.detectorVersion],
  ];
  $("facts").replaceChildren(...pairs.flatMap(([k, v]) => [element("dt", k), element("dd", v)]));
  $("workflow").hidden = alert.allowedStates.length === 0;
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
      $("queue").hidden = $("info").hidden = $("detail").hidden = true;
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
        await openAlert(selected.id);
      }
      throw error;
    }
  }, "Revisão registrada.");
});
