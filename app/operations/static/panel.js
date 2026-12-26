"use strict";
const LABELS = {
  aceitacao: "aceitação",
  RECENT_ACTIVITY: "atividade recente", UNDER_VERIFICATION: "informação em verificação",
  INSUFFICIENT_DATA: "dados insuficientes", OPEN: "aberto", IN_REVIEW: "em revisão",
  CONFIRMED: "confirmado", DISMISSED: "descartado", RESOLVED: "resolvido",
  UP: "em alta", DOWN: "em queda", STABLE: "estável", UNKNOWN: "desconhecida",
  TECHNICAL_FAILURE_RATE: "falhas técnicas", CATEGORY_MISMATCH: "categoria",
  ACTIVITY_DROP: "queda de atividade", REPORT_CLUSTER: "relatos agrupados",
  DATA_COVERAGE: "cobertura", RATE: "taxa", COUNT: "contagem",
  ALIMENTACAO: "alimentação", REFEICAO: "refeição",
};
// O contrato traz UTC. Toda data da tela passa por aqui, qualquer que seja o fuso do navegador.
const ZONE = {timeZone: "America/Sao_Paulo"};
const spDay = (value) => new Date(value).toLocaleDateString("pt-BR", ZONE);
const spTime = (value) => new Date(value).toLocaleString("pt-BR", ZONE);

function origin(e) {
  if (e.source !== "JAVA_API") return "histórico sintético";
  // A página pode ficar aberta ou ser relida depois: "hoje" só vale no próprio dia.
  const day = spDay(e.windowStartUtc);
  return "Java (" + (day === spDay(Date.now()) ? "hoje" : day) + (e.partialWindow ? ", janela parcial)" : ")");
}

function comparison(e) {
  return origin(e) + (e.referenceSource === "SYNTHETIC" ? " x histórico sintético" : "");
}

function coverageNote(e) {
  if (e.hiddenWindows === undefined) return "";
  return " (só horas publicadas; " + e.hiddenWindows +
    (e.hiddenWindows === 1 ? " hora oculta" : " horas ocultas") + " com 1 a 4 tentativas)";
}

// Contagem fica como veio. Taxa vira percentual, com o tamanho da amostra ao lado.
function measured(e, number, sample) {
  if (number === null || number === undefined) return "indisponível";
  if (e.metric !== "RATE") return String(number);
  const percent = number.toLocaleString("pt-BR", {style: "percent", maximumFractionDigits: 2});
  return percent + " de " + (sample ?? "amostra indisponível");
}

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

async function api(path, body, resource = "alerts") {
  const session = token;
  const response = await fetch("/v1/ops/" + resource + path, {
    method: body ? "POST" : "GET",
    headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json();
  if (token !== session) throw new Error("Sessão alterada.");
  if (!response.ok) {
    const error = new Error(data.message || "Falha na solicitação.");
    error.status = response.status;
    throw error;
  }
  return data;
}

async function list() {
  const { items } = await api("");
  await loadReports();
  await loadAppReports();
  const rows = {queue: [], info: []};
  for (const alert of items) {
    const actionable = alert.allowedStates.length > 0;
    const row = document.createElement("tr");
    const name = element("th", alert.unitName);
    name.scope = "row";
    row.append(name);
    const suggested = [...new Set(members(alert.id).map(r => label(r.suggestedClass)))];
    // Só o que ajuda a decidir qual abrir. Categoria vai junto do sinal; o resto está no detalhe.
    const signal = [label(alert.signal), label(alert.category)].join(" · ") +
      (suggested.length ? " · sugestão automática de " + suggested.join(", ") : "");
    const situation = label(alert.displayStatus) + (actionable ? " · revisão: " + label(alert.state) : "");
    for (const value of [comparison(alert.evidence), signal, situation,
      alert.sampleSize + coverageNote(alert.evidence), spDay(alert.evidence.windowStartUtc)]) {
      row.append(element("td", value));
    }
    const button = element("button", "Abrir");
    button.dataset.id = alert.id;
    button.setAttribute("aria-label", ["Abrir", alert.unitName, label(alert.signal),
      spDay(alert.evidence.windowStartUtc)].join(" "));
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
    ["Primeiro registro", spTime(alert.firstDetectedAt)],
    ["Situação", label(alert.displayStatus)],
    ["Sinal", label(alert.signal)],
    ["Categoria", label(alert.category)],
    ["Tendência", label(alert.trend)],
    ["Atualização (horário de São Paulo)", spTime(alert.updatedAt)],
    ["Estado da revisão", alert.allowedStates.length ? label(alert.state) : "somente leitura"],
    ["Fato observado", alert.observedFact],
    ["Hipótese sugerida", alert.suggestedHypothesis],
    ["Próxima verificação", alert.nextCheck],
    ["Janela (horário de São Paulo)", spTime(e.windowStartUtc) + " a " + spTime(e.windowEndUtc)],
    ["Observado / referência (" + label(e.metric) + ")",
      measured(e, e.observedValue, alert.sampleSize) + coverageNote(e) + " / " +
      measured(e, e.referenceValue, e.referenceSampleSize)],
    ["Amostra atual / de referência", alert.sampleSize + coverageNote(e) + " / " + value(e.referenceSampleSize)],
    ["Cobertura dos dados", value(e.dataCoverageRatio)],
    ["Falhas técnicas confirmadas", value(e.confirmedTechnicalFailures)],
    ["Recusas pessoais fora da taxa técnica", value(e.personalDeclines)],
    ["Recusas por categoria", value(e.categoryDeclines) + coverageNote(e)],
    ["Relatos distintos", value(e.reportCount) + (e.appReportCount === undefined ? "" :
      " (" + e.appReportCount + " do app, " + (e.reportCount - e.appReportCount) + " do roteiro sintético)")],
    ["Origem do observado", origin(e)],
    ["Origem da referência", e.referenceValue === null || e.referenceValue === undefined ? "sem referência" :
      (e.referenceSource || e.source) === "SYNTHETIC" ? "histórico sintético" : "Java"],
    ["Detector", alert.detectorVersion],
  ];
  $("facts").replaceChildren(...pairs.flatMap(([k, v]) => [element("dt", k), element("dd", v)]));
  renderMembers();
  $("workflow").hidden = alert.allowedStates.length === 0;
  $("history").replaceChildren(...alert.reviews.map((r) => element("li",
    spTime(r.at) + ", " + r.operator + ": " + label(r.from_state) +
    " → " + label(r.state) + ". " + r.justification)));
  $("state").replaceChildren(...alert.allowedStates.map((s) => {
    const option = element("option", label(s));
    option.value = s;
    return option;
  }));
  $("detail").hidden = false;
  $("detail-title").focus();
}

// Sucesso e andamento vão para role="status"; erro vai para role="alert", que o leitor de tela interrompe para ler.
async function run(action, done) {
  $("error").textContent = "";
  $("status").textContent = "Carregando…";
  try {
    await action();
    $("status").textContent = done || "";
  } catch (error) {
    if (error.status === 401) {
      token = "";
      clearReports();
      $("queue").hidden = $("info").hidden = $("detail").hidden = true;
    }
    $("status").textContent = "";
    $("error").textContent = error.message;
  }
}

$("login").addEventListener("submit", (event) => {
  event.preventDefault();
  clearReports();
  $("queue").hidden = $("info").hidden = $("detail").hidden = true;
  selected = null;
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

let reports = [];
const members = id => reports.filter(r => r.alertId === id);
const currentReport = () => reports.find(r => r.reportId === $("report").value);

function expandReports(open) {
  $("reports").hidden = !open;
  $("toggle-reports").setAttribute("aria-expanded", String(open));
}
$("toggle-reports").addEventListener("click", () => expandReports($("reports").hidden));

function clearReports() {
  reports = [];
  $("app-reports").hidden = true;
  $("app-report-list").replaceChildren();
  $("toggle-reports").hidden = true;
  expandReports(false);
  for (const id of ["report", "excerpt", "members", "report-title", "decisions", "unit", "unit-notice", "report-error"]) {
    $(id).replaceChildren();
  }
  $("reason").value = "";
}

async function loadAppReports() {
  let items = [];
  try {
    ({items} = await api("", null, "app-reports"));
  } catch (error) {
    if (error.status === 401) throw error;
    $("report-error").textContent = "Relatos do app indisponíveis. A fila de alertas continua disponível.";
  }
  $("app-reports").hidden = items.length === 0;
  // textContent: o texto da pessoa nunca é interpretado como HTML.
  $("app-report-list").replaceChildren(...items.map(r => element("li",
    [r.unitName, spTime(r.reportedAt),
      "pessoa " + r.person + " nesta loja", r.text].join(" · "))));
}

async function loadReports(preferred = $("report").value) {
  const session = token;
  try {
    const {items} = await api("", null, "reports");
    if (session !== token) return;
    reports = items.sort((a,b) => Number(b.needsUnitConfirmation) - Number(a.needsUnitConfirmation));
    $("report-error").textContent = "";
    if (!reports.length) { clearReports(); return; }
    $("toggle-reports").hidden = false;
    $("report").replaceChildren(...reports.map(r => {
      const option = element("option", [r.reportId, label(r.suggestedClass),
        r.needsUnitConfirmation ? "confirmar unidade" : r.unitNames[r.reviews.at(-1)?.merchantId ?? r.merchantId],
        r.reviews.length ? "revisado" : "sem revisão"].join(" · "));
      option.value = r.reportId;
      return option;
    }));
    if (reports.some(r => r.reportId === preferred)) $("report").value = preferred;
    renderReport();
    renderMembers();
  } catch (error) {
    clearReports();
    if (error.status === 401) throw error;
    $("report-error").textContent = "Relatos indisponíveis. A fila de alertas continua disponível.";
  }
}

function renderMembers() {
  const container = $("members");
  container.replaceChildren();
  if (selected?.signal !== "REPORT_CLUSTER") return;
  const group = members(selected.id);
  if (!group.length) return;
  container.append(element("h3", "Relatos do grupo · sugestão automática (macro-F1 no teste 0,688)"));
  for (const r of group) {
    const last = r.reviews.at(-1);
    const button = element("button", "Revisar " + r.reportId + " · " + label(r.suggestedClass) +
      (last ? " · decisão humana " + label(last.reviewedClass) : ""));
    button.type = "button";
    button.addEventListener("click", () => {
      expandReports(true);
      $("report").value = r.reportId;
      renderReport();
      $("report-title").focus();
    });
    container.append(button);
  }
}

function renderReport() {
  const r = currentReport();
  const last = r.reviews.at(-1);
  $("report-title").textContent = r.reportId + " · sugestão automática de " + label(r.suggestedClass);
  $("excerpt").textContent = r.excerpt || "Trecho indisponível fora da demonstração verificada.";
  $("reason").value = "";
  $("reviewed-class").value = last?.reviewedClass ?? r.suggestedClass;
  $("unit").replaceChildren(...r.candidateMerchantIds.map(mid => {
    const option = element("option", r.unitNames[mid]);
    option.value = mid;
    return option;
  }));
  if (r.needsUnitConfirmation) {
    const pending = element("option", "Manter confirmação pendente");
    pending.value = "";
    $("unit").prepend(pending);
  }
  $("unit").value = last?.merchantId ?? r.merchantId ?? "";
  $("unit").disabled = r.candidateMerchantIds.length === 0;
  $("unit-notice").textContent = !r.needsUnitConfirmation ? "Unidade identificada." :
    (r.candidateMerchantIds.length ? "Unidade ambígua. Confirme apenas com evidência adicional." :
      "Sem candidatos. A confirmação da unidade fica pendente. Você pode revisar a classe.");
  $("decisions").replaceChildren(...r.reviews.map(d => element("li",
    [spTime(d.at), d.operator, label(d.reviewedClass), r.unitNames[d.merchantId] || "unidade pendente",
      d.justification].join(" · "))));
  $("return-group").hidden = !r.alertId || r.alertId !== selected?.id || $("detail").hidden;
}

$("return-group").addEventListener("click", () => $("detail-title").focus());
$("report").addEventListener("change", renderReport);
$("classification").addEventListener("submit", event => {
  event.preventDefault();
  const r = currentReport();
  run(async () => {
    try {
      await api("/" + encodeURIComponent(r.reportId) + "/reviews", {
        version: r.version, reviewedClass: $("reviewed-class").value,
        merchantId: $("unit").value || null, justification: $("reason").value,
      }, "reports");
    } catch (error) {
      if (error.status === 409) await loadReports(r.reportId);
      throw error;
    }
    await loadReports(r.reportId);
    $("report-title").focus();
  }, "Decisão registrada. A sugestão original foi preservada.");
});
