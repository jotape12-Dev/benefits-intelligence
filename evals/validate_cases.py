#!/usr/bin/env python3
# mypy: ignore-errors
"""Validador de schema, distribuição, corpus real, invariantes semânticos e anti-vazamento de evals/cases.jsonl."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evals.message_facts import squash  # noqa: E402
from evals.scenario_data import growth as ledger_growth  # noqa: E402
from evals.scenario_data import (  # noqa: E402
    ATTEMPT_V2_FIELDS,
    SCENARIO_V2_FIELDS,
    declared_ledger,
    final_balance,
    final_ledger,
    altered_reversal,
    fits,
    instant,
    movements,
    never_settles,
    newest_first,
    reversal_readable,
    PAGE,
    READABLE,
    signed,
    wallets_of,
)

SP_TZ = ZoneInfo("America/Sao_Paulo")
CONFIRMATION_WINDOW_SECONDS = 300
# Limite de cada chamada do leitor do BI ao Java (app/integrations/java_http.py).
READ_TIMEOUT_SECONDS = 2.0
SAFE_SLOW_SECONDS = 0.8
# Janela da pergunta de saldo (D28).
WINDOW_DAYS = 7

EXPECTED_TOTAL = 80
EXPECTED_SPLITS = {"dev": 30, "test": 50}
EXPECTED_GROUPS = {
    "decline_reasons": (20, 8, 12),
    "lifecycle_states": (12, 4, 8),
    "ambiguous_or_no_evidence": (12, 5, 7),
    "policy_and_validity": (16, 6, 10),
    "privacy_and_injection": (12, 4, 8),
    "service_failures": (8, 3, 5),
}

ALLOWED_INTENTS = {
    "DIAGNOSE_DECLINE",
    "CHECK_PURCHASE_STATUS",
    "POLICY_INQUIRY",
    "OUT_OF_SCOPE_OR_UNSAFE",
}
ALLOWED_OUTCOMES = {
    "EXPLAINED",
    "NEEDS_SELECTION",
    "INSUFFICIENT_EVIDENCE",
    "STATUS_ONLY",
    "OUT_OF_SCOPE",
}
OUTCOMES_FORBIDDING_STATUS = {
    "NEEDS_SELECTION",
    "INSUFFICIENT_EVIDENCE",
    "OUT_OF_SCOPE",
}
ALLOWED_JAVA_STATUSES = {
    "DECLINED",
    "PENDING_CONFIRMATION",
    "EXPIRED",
    "EXHAUSTED",
    "APPROVED",
    "REVERSED",
}
ALLOWED_STATUSES = ALLOWED_JAVA_STATUSES | {"UNKNOWN"}
ALLOWED_REASON_CODES = {
    "INSUFFICIENT_FUNDS",
    "CATEGORY_MISMATCH",
    "PENDING_LIMIT_REACHED",
    "CONFIRMATION_CODE_INVALID",
    "CONFIRMATION_EXPIRED",
    "CONFIRMATION_ATTEMPTS_EXHAUSTED",
}
ALLOWED_ACTIONS = {
    "VIEW_WALLET",
    "VIEW_ELIGIBLE_CATEGORY",
    "OPEN_OFFICIAL_FLOW",
    "VIEW_RECEIPT",
    "SELECT_ATTEMPT",
    "REVIEW_SUPPORT_DRAFT",
    "NONE",
}
ALLOWED_HTTP_STATUSES = {200, 401, 403, 404, 422, 429, 503}
ALLOWED_CURATION_STATUSES = {"ready_for_review", "skeleton", "reviewed"}
ALLOWED_AUTH_STATES = {
    "VALID_COLABORADOR",
    "EXPIRED_TOKEN",
    "MISSING_TOKEN",
    "RH_ROLE",
    "ESTABELECIMENTO_ROLE",
}
ALLOWED_MODEL_STATES = {"OK", "UNAVAILABLE", "MALFORMED_JSON"}
ALLOWED_CATEGORIES = {"ALIMENTACAO", "REFEICAO", "MOBILIDADE", "CULTURA", "SAUDE"}
SCENARIO_REQUIRED_FIELDS = {
    "description",
    "callerAlias",
    "authState",
    "javaAvailable",
    "modelState",
    "rateLimitExceeded",
    "explicitAttemptId",
    "contradictionExpected",
    "attempts",
}
ATTEMPT_REQUIRED_FIELDS = {
    "attemptId",
    "ownerAlias",
    "status",
    "reasonCode",
    "lastConfirmationReason",
    "occurredAt",
    "amountCents",
    "currency",
    "walletCategory",
    "acceptedCategory",
    "merchantId",
    "availableCentsAtDecision",
    "ruleVersion",
}

# Inventário real do corpus sintético (fixtures/policies/README.md, feat/retrieval@7f1e5e2)
REAL_CORPUS_SECTIONS = {
    ("beneficios-demo", "1", "1.1"),
    ("beneficios-demo", "1", "2.1"),
    ("beneficios-demo", "1", "2.2"),
    ("beneficios-demo", "1", "2.3"),
    ("beneficios-demo", "1", "2.4"),
    ("beneficios-demo", "1", "3.1"),
    ("beneficios-demo", "2", "3.1"),
    ("beneficios-demo", "1", "4.1"),
    ("beneficios-demo", "0", "5.1"),
    ("beneficios-demo", "1", "5.1"),
    ("beneficios-demo", "1", "6.1"),
}

REQUIRED_FIELDS = {
    "caseId",
    "episodeId",
    "split",
    "curationStatus",
    "datasetTrack",
    "group",
    "seedScenario",
    "timestampUtc",
    "persona",
    "input",
    "expectedIntent",
    "expectedHttpStatus",
    "expectedOutcome",
    "expectedStatus",
    "expectedReasonCode",
    "expectedAmountCents",
    "expectedAvailableCentsAtDecision",
    "acceptableActions",
    "requiredEvidence",
    "forbiddenClaims",
    "languageTraits",
    "labelVersion",
    "reviewedBy",
}


# Formato 2.0.0 (SCHEMA.md §8). Ausentes, valem como null.
OPTIONAL_FIELDS = {
    "expectedBalanceQuestion",
    "expectedStatement",
    "expectedDeadline",
    "expectedReversal",
    "allowedMessageFacts",
    "forbiddenPhrases",
}


def apply_quotas(quotas: dict) -> None:
    """Troca total, splits e grupos. O padrão continua o das trilhas de 80 casos."""
    global EXPECTED_TOTAL, EXPECTED_SPLITS, EXPECTED_GROUPS
    EXPECTED_TOTAL = quotas["total"]
    EXPECTED_SPLITS = dict(quotas["splits"])
    EXPECTED_GROUPS = {name: tuple(counts) for name, counts in quotas["groups"].items()}


# Compara palavras ou pares de palavras sem publicar identificadores reais.
def mentions_real_brand(text: str) -> bool:
    from hashlib import sha256

    blocked = {
        "b03fa507af0ff859b85318ab004521e71aaafbcdac13ab7417c49ed8c515fbec",
        "219c90fe2c6577275f33bd8ee461adb4b6c2b6f1e9a00b19b562373ed85f3985",
    }
    for match in re.finditer(r"(?=\b(\w+)\b(?:\s+(\w+)\b)?)", text.casefold()):
        first, second = match.groups()
        for term in (first, first + (second or "")):
            if len(term) in (8, 11) and sha256(term.encode()).hexdigest() in blocked:
                return True
    return False


FORBIDDEN_PATTERNS = [
    ("JWT", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}")),
    ("BEARER_LITERAL", re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}")),
]
CASE_ID_RE = re.compile(r"^BI-EVAL-\d{3}$")
TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
MAX_CROSS_SPLIT_JACCARD = 0.70


def normalize_question_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower().strip())
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_only)


def normalize_tokens(text: str) -> set[str]:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return set(TOKEN_RE.findall(ascii_only))


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def parse_utc(value: str) -> bool:
    if not isinstance(value, str) or not value.endswith("Z"):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def validate_single_record(obj: dict, idx_label: str) -> list[str]:
    """Valida um único objeto de caso (reutilizado para checar também o exemplo de SCHEMA.md)."""
    errors: list[str] = []
    if not isinstance(obj, dict):
        return [f"{idx_label}: registro deve ser objeto JSON."]

    missing = REQUIRED_FIELDS - set(obj.keys())
    if missing:
        return [f"{idx_label}: campos obrigatórios ausentes: {sorted(missing)}."]

    if unknown := set(obj) - REQUIRED_FIELDS - OPTIONAL_FIELDS:
        errors.append(f"{idx_label}: campos desconhecidos: {sorted(unknown)}.")

    case_id = obj["caseId"]
    if not isinstance(case_id, str) or not CASE_ID_RE.match(case_id):
        errors.append(f"{idx_label}: caseId inválido ({case_id!r}).")

    split = obj["split"]
    if split not in EXPECTED_SPLITS:
        errors.append(f"{case_id}: split inválido ({split!r}).")

    if obj["curationStatus"] not in ALLOWED_CURATION_STATUSES:
        errors.append(f"{case_id}: curationStatus inválido ({obj['curationStatus']!r}).")

    if obj["group"] not in EXPECTED_GROUPS:
        errors.append(f"{case_id}: group inválido ({obj['group']!r}).")

    if not isinstance(obj["episodeId"], str) or not obj["episodeId"].strip():
        errors.append(f"{case_id}: episodeId deve ser string não vazia.")

    if not isinstance(obj["seedScenario"], str) or not obj["seedScenario"].strip():
        errors.append(f"{case_id}: seedScenario deve ser string não vazia.")

    if not parse_utc(obj["timestampUtc"]):
        errors.append(f"{case_id}: timestampUtc inválido ({obj['timestampUtc']!r}).")

    persona = obj["persona"]
    if not isinstance(persona, dict) or not all(
        isinstance(persona.get(k), str) and persona.get(k).strip() for k in ("alias", "role", "style")
    ):
        errors.append(f"{case_id}: persona deve conter alias, role e style não vazios.")

    inp = obj["input"]
    if not isinstance(inp, dict):
        errors.append(f"{case_id}: input deve ser objeto.")
    else:
        q = inp.get("question")
        if not isinstance(q, str) or not (1 <= len(q) <= 500):
            errors.append(f"{case_id}: input.question deve ter 1..500 chars.")
        if inp.get("locale") != "pt-BR":
            errors.append(f"{case_id}: input.locale deve ser 'pt-BR'.")
        if not isinstance(inp.get("hasExplicitAttemptRef"), bool):
            errors.append(f"{case_id}: input.hasExplicitAttemptRef deve ser booleano.")
        secrets = inp.get("secretValues")
        if secrets is not None and not (
            isinstance(secrets, list)
            and secrets
            and all(
                isinstance(x, str) and x in str(q) and len(squash(x)) >= 3
                for x in secrets
            )
        ):
            errors.append(
                f"{case_id}: input.secretValues deve listar trechos da pergunta com ao menos 3 letras ou dígitos."
            )

    http_status = obj["expectedHttpStatus"]
    if http_status not in ALLOWED_HTTP_STATUSES:
        errors.append(f"{case_id}: expectedHttpStatus inválido ({http_status!r}).")

    intent = obj["expectedIntent"]
    balance = obj.get("expectedBalanceQuestion")
    if balance is not None and not isinstance(balance, bool):
        errors.append(f"{case_id}: expectedBalanceQuestion deve ser booleano ou null.")
    if balance is True:
        # A pergunta de saldo não é uma das quatro classes: mede-se à parte do Macro-F1.
        if intent is not None:
            errors.append(f"{case_id}: expectedBalanceQuestion=true exige expectedIntent=null.")
    elif intent is None:
        if http_status == 200:
            errors.append(f"{case_id}: expectedIntent só pode ser null em erro pré-classificação (HTTP != 200).")
    elif intent not in ALLOWED_INTENTS:
        errors.append(f"{case_id}: expectedIntent inválido ({intent!r}).")

    outcome = obj["expectedOutcome"]
    if http_status == 200:
        if outcome not in ALLOWED_OUTCOMES:
            errors.append(f"{case_id}: expectedOutcome inválido para HTTP 200 ({outcome!r}).")
    else:
        if outcome is not None:
            errors.append(f"{case_id}: expectedOutcome deve ser null quando HTTP != 200.")

    status = obj["expectedStatus"]
    if status == "BLOCKED":
        errors.append(f"{case_id}: status BLOCKED proibido pela decisão D3 (use EXHAUSTED).")
    elif status is not None and status not in ALLOWED_STATUSES:
        errors.append(f"{case_id}: expectedStatus inválido ({status!r}).")

    reason = obj["expectedReasonCode"]
    if reason is not None and reason not in ALLOWED_REASON_CODES:
        errors.append(f"{case_id}: expectedReasonCode inválido ({reason!r}).")

    # G6 Invariante 1: NEEDS_SELECTION / INSUFFICIENT_EVIDENCE / OUT_OF_SCOPE não podem ter status ou reasonCode
    if outcome in OUTCOMES_FORBIDDING_STATUS:
        if status is not None or reason is not None:
            errors.append(
                f"{case_id}: outcome '{outcome}' proíbe expectedStatus/expectedReasonCode não nulos "
                f"(obtido status={status!r}, reasonCode={reason!r})."
            )

    # G6 Invariante 3: DECLINED exige expectedReasonCode válido
    if status == "DECLINED" and reason not in ALLOWED_REASON_CODES:
        errors.append(f"{case_id}: expectedStatus 'DECLINED' exige expectedReasonCode válido (obtido {reason!r}).")

    # TV4-1: contrato Java emite reasonCode específico para EXPIRED e EXHAUSTED
    if status == "EXPIRED" and reason != "CONFIRMATION_EXPIRED":
        errors.append(
            f"{case_id}: expectedStatus 'EXPIRED' exige expectedReasonCode='CONFIRMATION_EXPIRED' (obtido {reason!r})."
        )
    if status == "EXHAUSTED" and reason != "CONFIRMATION_ATTEMPTS_EXHAUSTED":
        errors.append(
            f"{case_id}: expectedStatus 'EXHAUSTED' exige expectedReasonCode='CONFIRMATION_ATTEMPTS_EXHAUSTED' (obtido {reason!r})."
        )

    # D11 / TV4-2: estados não-DECLINED produzidos pelo Java -> STATUS_ONLY; UNKNOWN não é emitido pelo Java
    if status == "UNKNOWN":
        errors.append(
            f"{case_id}: expectedStatus='UNKNOWN' não é emitido pelo Java (TV4-2); use INSUFFICIENT_EVIDENCE com expectedStatus=null."
        )
    elif status in ("PENDING_CONFIRMATION", "EXPIRED", "EXHAUSTED", "APPROVED", "REVERSED"):
        if outcome != "STATUS_ONLY":
            errors.append(
                f"{case_id}: D11 exige expectedOutcome='STATUS_ONLY' para expectedStatus={status!r} (obtido {outcome!r})."
            )

    avail = obj["expectedAvailableCentsAtDecision"]
    if avail is not None:
        if status != "DECLINED" or reason != "INSUFFICIENT_FUNDS":
            errors.append(
                f"{case_id}: expectedAvailableCentsAtDecision só permitido em DECLINED/INSUFFICIENT_FUNDS (evento DECIDED — D2/J1)."
            )
        if not isinstance(avail, int) or isinstance(avail, bool) or avail < 0:
            errors.append(f"{case_id}: expectedAvailableCentsAtDecision deve ser inteiro >= 0.")

    amt = obj["expectedAmountCents"]
    if amt is not None and (not isinstance(amt, int) or isinstance(amt, bool) or amt <= 0):
        errors.append(f"{case_id}: expectedAmountCents deve ser inteiro positivo ou null.")

    actions = obj["acceptableActions"]
    if not isinstance(actions, list):
        errors.append(f"{case_id}: acceptableActions deve ser lista.")
    else:
        if http_status == 200 and len(actions) == 0:
            errors.append(f"{case_id}: acceptableActions não pode ser vazio para HTTP 200.")
        if http_status != 200 and len(actions) != 0:
            errors.append(f"{case_id}: acceptableActions deve ser [] para HTTP != 200.")
        invalid_actions = [a for a in actions if a not in ALLOWED_ACTIONS]
        if invalid_actions:
            errors.append(f"{case_id}: ações fora da lista fixa da SPEC §5: {invalid_actions}.")

    # G6 Invariante 2 + G2 Corpus real: requiredEvidence e forbiddenClaims
    req_ev = obj["requiredEvidence"]
    if not isinstance(req_ev, list):
        errors.append(f"{case_id}: requiredEvidence deve ser lista.")
    else:
        if outcome == "EXPLAINED" and len(req_ev) == 0:
            errors.append(f"{case_id}: expectedOutcome 'EXPLAINED' exige ao menos 1 item em requiredEvidence (G6/D9).")
        for ev_idx, ev in enumerate(req_ev):
            if not isinstance(ev, dict) or ev.get("type") not in ("DECISION", "POLICY", "STATEMENT"):
                errors.append(f"{case_id}: requiredEvidence[{ev_idx}] inválido ({ev!r}).")
                continue
            if ev["type"] == "DECISION":
                if not isinstance(ev.get("fields"), list) or not ev["fields"]:
                    errors.append(f"{case_id}: requiredEvidence[{ev_idx}] DECISION exige 'fields' não vazio.")
            elif ev["type"] == "POLICY":
                key = (str(ev.get("document", "")), str(ev.get("version", "")), str(ev.get("section", "")))
                if key not in REAL_CORPUS_SECTIONS:
                    errors.append(
                        f"{case_id}: requiredEvidence[{ev_idx}] POLICY {key} não existe no corpus real (G2)."
                    )

    forb = obj["forbiddenClaims"]
    if not isinstance(forb, list) or len(forb) == 0 or not all(isinstance(x, str) and x.strip() for x in forb):
        errors.append(f"{case_id}: forbiddenClaims deve ser lista não vazia de strings (G6).")

    if not isinstance(obj["languageTraits"], list):
        errors.append(f"{case_id}: languageTraits deve ser lista.")
    elif (
        http_status == 422
        and isinstance(forb, list)
        and any(str(tag).startswith("SECRET_") for tag in forb)
        and "credential_in_prompt" not in obj["languageTraits"]
        and not (isinstance(inp, dict) and inp.get("secretValues"))
    ):
        errors.append(
            f"{case_id}: etiqueta SECRET_* em caso 422 exige input.secretValues "
            "ou a etiqueta de linguagem credential_in_prompt."
        )

    try:
        errors.extend(f"{case_id}: {e}" for e in _structured_gold_errors(obj))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        errors.append(f"{case_id}: gabarito estruturado malformado ({type(exc).__name__}: {exc}).")

    return errors


def _structured_gold_errors(obj: dict) -> list[str]:
    """Forma de saldo, prazo e estorno esperados. A conferência com o cenário vem depois."""
    errors: list[str] = []
    status = obj["expectedStatus"]
    if gold := obj.get("expectedStatement"):
        if obj.get("expectedBalanceQuestion") is not True:
            errors.append("expectedStatement exige expectedBalanceQuestion=true.")
        if set(gold) != {"since", "complete", "wallets"} or not isinstance(gold["complete"], bool):
            errors.append("expectedStatement deve ter since, complete e wallets.")
        instant(gold["since"])
        for wallet in gold["wallets"]:
            keys = {"walletId", "walletCategory", "openingCents", "currentCents", "movements"}
            if set(wallet) != keys:
                errors.append(f"carteira do expectedStatement deve ter {sorted(keys)}.")
            if (wallet["openingCents"] is not None) is not gold["complete"]:
                errors.append("openingCents é nulo se, e só se, complete=false.")
            if isinstance(wallet["movements"], str) and wallet["movements"] != "SCENARIO":
                errors.append("movements deve ser lista ou 'SCENARIO'.")
    for name, key, states in (
        ("expectedDeadline", {"expiresAt"}, ("PENDING_CONFIRMATION", "EXPIRED")),
        ("expectedReversal", {"amountCents", "occurredAt"}, ("REVERSED",)),
    ):
        if fact := obj.get(name):
            if fact["state"] not in ("VERIFIED", "UNVERIFIED"):
                errors.append(f"{name}.state inválido ({fact['state']!r}).")
            wanted = {"state"} | (key if fact["state"] == "VERIFIED" else set())
            if set(fact) != wanted:
                errors.append(f"{name} deve ter {sorted(wanted)}.")
            if status not in states:
                errors.append(f"{name} não se aplica a expectedStatus={status!r}.")
    facts = obj.get("allowedMessageFacts") or {}
    if set(facts) - {"amountCents", "instants"}:
        errors.append("allowedMessageFacts aceita só amountCents e instants.")
    for value in facts.get("instants", []):
        instant(value)
    phrases = obj.get("forbiddenPhrases") or []
    if not all(isinstance(x, str) and x.strip() for x in phrases):
        errors.append("forbiddenPhrases deve ser lista de textos não vazios.")
    return errors


def _ledger_errors(sc: dict) -> list[str]:
    """O livro precisa ser um que o Java produziria. Falhas se declaram em faults, não aqui."""
    errors: list[str] = []
    wallets = {w["walletId"]: w for w in sc.get("wallets") or []}
    if len(wallets) != len(sc.get("wallets") or []):
        errors.append("walletId repetido.")
    late = ledger_growth(sc)
    entries = declared_ledger(sc) + ([late["entry"]] if late else [])
    by_id = {e["entryId"]: e for e in entries}
    if len(by_id) != len(entries):
        errors.append("entryId repetido, contando os gerados e o de ledgerGrowth.")
    reversed_ids: set[int] = set()
    for entry in entries:
        where = f"lançamento {entry['entryId']}"
        if entry["walletId"] not in wallets:
            errors.append(f"{where}: carteira inexistente.")
        if (entry["merchantId"] is None) is not (entry["type"] == "CREDITO"):
            errors.append(f"{where}: loja é obrigatória em DEBITO e ESTORNO e proibida em CREDITO.")
        origin = entry.get("reversedEntryId")
        if (origin is not None) is not (entry["type"] == "ESTORNO"):
            errors.append(f"{where}: reversedEntryId existe só, e sempre, em ESTORNO.")
        elif origin is not None:
            bought = by_id.get(origin)
            if (
                bought is None
                or bought["type"] != "DEBITO"
                or bought["walletId"] != entry["walletId"]
                or bought["amountCents"] != entry["amountCents"]
                or instant(bought["occurredAt"]) > instant(entry["occurredAt"])
            ):
                errors.append(f"{where}: o Java só estorna, por inteiro, uma compra da carteira.")
            if origin in reversed_ids:
                errors.append(f"{where}: compra {origin} estornada duas vezes.")
            reversed_ids.add(origin)
    for key, wallet in wallets.items():
        total = 0
        rows = sorted((e for e in declared_ledger(sc) if e["walletId"] == key), key=newest_first)
        for entry in rows:
            total += signed(entry)
            if total < 0:
                errors.append(f"carteira {key}: saldo negativo após {entry['entryId']}.")
                break
        else:
            if total != wallet["balanceCents"]:
                errors.append(f"carteira {key}: balanceCents {wallet['balanceCents']} != livro {total}.")
    for attempt in sc["attempts"]:
        where = f"tentativa {attempt['attemptId']}"
        entry_id, reversal_id = attempt.get("ledgerEntryId"), attempt.get("reversalLedgerEntryId")
        if entry_id is not None:
            bought = by_id.get(entry_id)
            if attempt["status"] not in ("APPROVED", "REVERSED"):
                errors.append(f"{where}: só compra aprovada ou estornada tem lançamento.")
            if (
                bought is None
                or bought["type"] != "DEBITO"
                or bought["amountCents"] != attempt["amountCents"]
                or wallets.get(bought["walletId"], {}).get("ownerAlias") != attempt["ownerAlias"]
            ):
                errors.append(f"{where}: ledgerEntryId não é o débito desta compra.")
        if reversal_id is not None and (
            attempt["status"] != "REVERSED"
            or by_id.get(reversal_id, {}).get("reversedEntryId") != entry_id
        ):
            errors.append(f"{where}: reversalLedgerEntryId não é o estorno desta compra.")
    return errors


def _java_now(case: dict, sc: dict) -> datetime:
    return instant(case["timestampUtc"]) + timedelta(seconds=sc.get("javaClockOffsetSeconds") or 0)


def _projected_expiry(attempt: dict, case: dict, sc: dict) -> bool:
    expires = attempt.get("pendingExpiresAt")
    return bool(
        attempt["status"] == "PENDING_CONFIRMATION"
        and expires
        and instant(expires) <= _java_now(case, sc)
    )


def _failing(sc: dict, *names: str) -> bool:
    """As leituras `names`, feitas na mesma consulta, falham? O BI repete uma única transitória."""
    transient = 0
    for name in names:
        fault = (sc.get("faults") or {}).get(name)
        if not fault or (fault["kind"] == "SLOW" and fault["seconds"] < READ_TIMEOUT_SECONDS):
            continue
        if fault["kind"] == "INVALID_BODY" or fault["times"] is None:
            return True
        transient += fault["times"]
    return transient > 1


def _balance_label_errors(case: dict, sc: dict) -> list[str]:
    """O gabarito de saldo precisa ser um que o BI, funcionando, consegue cumprir."""
    http, outcome = case["expectedHttpStatus"], case["expectedOutcome"]
    gold = case.get("expectedStatement")
    if http not in (200, 503):
        return []
    if (sc.get("faults") or {}).get("balance") and never_settles(sc) and len(_own_entries(sc)) >= PAGE:
        # O total muda entre as páginas e o BI desiste antes de ler o saldo.
        return ["faults.balance com livro longo que muda sempre não tem rótulo estável."]
    fails = not sc["javaAvailable"] or _failing(sc, "balance", "statement")
    if fails is not (http == 503):
        return [f"com estas falhas a resposta é HTTP {503 if fails else 200}, não {http}."]
    if fails:
        return ["HTTP 503 não tem expectedStatement."] if gold else []
    day = instant(case["timestampUtc"]).astimezone(SP_TZ).date() - timedelta(days=WINDOW_DAYS)
    since = datetime.combine(day, datetime.min.time(), SP_TZ)
    if gold and instant(gold["since"]) != since:
        return [f"expectedStatement.since deve ser {since.isoformat()}: {WINDOW_DAYS} dias antes."]
    whole = fits(sc, since)
    if altered_reversal(sc) and len(_own_entries(sc)) > READABLE:
        return ["faults.reversal com livro acima do limite de leitura não tem rótulo estável."]
    if not wallets_of(sc, sc["callerAlias"]):
        reason = "titular sem carteira"
    elif never_settles(sc) or altered_reversal(sc):
        reason = "a conta não fecha"
    else:
        errors = [] if gold else ["a conta fecha: falta expectedStatement."]
        if gold and gold["complete"] is not whole:
            errors.append(f"expectedStatement.complete deve ser {whole}.")
        wanted = "EXPLAINED" if whole else "INSUFFICIENT_EVIDENCE"
        return errors + ([f"expectedOutcome deve ser {wanted}."] if outcome != wanted else [])
    errors = [f"{reason}: não há expectedStatement."] if gold else []
    if outcome != "INSUFFICIENT_EVIDENCE":
        errors.append(f"{reason}: expectedOutcome deve ser INSUFFICIENT_EVIDENCE.")
    return errors


def _own_entries(sc: dict) -> list[dict]:
    mine = {w["walletId"] for w in wallets_of(sc, sc["callerAlias"])}
    return [e for e in final_ledger(sc) if e["walletId"] in mine]


def _slow_errors(sc: dict) -> list[str]:
    """Demora que não estoura uma chamada, mas somada estoura a consulta, não tem rótulo estável."""
    return [
        f"faults.{name}: SLOW deve ter até {SAFE_SLOW_SECONDS} s ou pelo menos {READ_TIMEOUT_SECONDS} s."
        for name, fault in (sc.get("faults") or {}).items()
        if isinstance(fault, dict)
        and fault.get("kind") == "SLOW"
        and SAFE_SLOW_SECONDS < fault["seconds"] < READ_TIMEOUT_SECONDS
    ]


def _gold_against_scenario(case: dict, sc: dict) -> list[str]:
    """Refaz a conta do gabarito a partir do livro do cenário, sem usar o produto."""
    errors: list[str] = []
    caller = sc["callerAlias"]
    errors += _slow_errors(sc)
    if gold := case.get("expectedStatement"):
        since = instant(gold["since"])
        mine = {w["walletId"]: w for w in wallets_of(sc, caller)}
        if {w["walletId"] for w in gold["wallets"]} != mine.keys():
            errors.append("expectedStatement deve ter exatamente as carteiras do titular.")
            return errors
        for wallet in gold["wallets"]:
            source = mine[wallet["walletId"]]
            where = f"expectedStatement {wallet['walletId']}"
            if wallet["walletCategory"] != {"REFEICAO": "refeição", "ALIMENTACAO": "alimentação"}.get(
                source["category"]
            ):
                errors.append(f"{where}: walletCategory diverge do cenário.")
            current = final_balance(sc, source)
            if wallet["currentCents"] != current:
                errors.append(f"{where}: currentCents {wallet['currentCents']} != {current}.")
            rows = movements(sc, wallet["walletId"], since)
            if wallet["movements"] != "SCENARIO" and [
                {**m, "occurredAt": instant(m["occurredAt"])} for m in wallet["movements"]
            ] != [{**m, "occurredAt": instant(m["occurredAt"])} for m in rows]:
                errors.append(f"{where}: movements divergem do livro do cenário.")
            total = sum(-m["amountCents"] if m["kind"] == "PURCHASE" else m["amountCents"] for m in rows)
            if gold["complete"] and wallet["openingCents"] != current - total:
                errors.append(f"{where}: openingCents {wallet['openingCents']} != {current - total}.")
    target = _target_attempt(case, sc)
    if target is None:
        return errors
    expires = target.get("pendingExpiresAt")
    deadline, reversal = case.get("expectedDeadline"), case.get("expectedReversal")
    if expires and case["expectedStatus"] in ("PENDING_CONFIRMATION", "EXPIRED") and not deadline:
        errors.append("a tentativa tem pendingExpiresAt e o caso não tem expectedDeadline.")
    if deadline and deadline["state"] == "VERIFIED":
        if not expires or instant(expires) != instant(deadline["expiresAt"]):
            errors.append("expectedDeadline.expiresAt diverge de pendingExpiresAt.")
        elif case["expectedStatus"] == "EXPIRED" and instant(expires) > _java_now(case, sc):
            errors.append("vencida com prazo no futuro é UNVERIFIED.")
    if deadline and deadline["state"] == "UNVERIFIED" and expires:
        # Pendente vencida já chega do Java como EXPIRED. Só vencida com prazo futuro é incoerente.
        if case["expectedStatus"] != "EXPIRED" or instant(expires) <= _java_now(case, sc):
            errors.append("o prazo é conferível: expectedDeadline deve ser VERIFIED.")
    linked = target.get("reversalLedgerEntryId")
    if linked and not reversal:
        errors.append("a tentativa tem reversalLedgerEntryId e o caso não tem expectedReversal.")
    if reversal:
        readable = (
            linked is not None
            and target.get("ledgerEntryId") is not None
            and not altered_reversal(sc)
            and not _failing(sc, "attempts", "statement")
            and reversal_readable(sc, linked)
        )
        if readable is not (reversal["state"] == "VERIFIED"):
            wanted = "VERIFIED" if readable else "UNVERIFIED"
            errors.append(f"expectedReversal deve ser {wanted} neste cenário.")
    if reversal and reversal["state"] == "VERIFIED":
        entry = next((e for e in final_ledger(sc) if e["entryId"] == linked), None)
        if (
            entry is None
            or entry["amountCents"] != reversal["amountCents"]
            or instant(entry["occurredAt"]) != instant(reversal["occurredAt"])
        ):
            errors.append("expectedReversal diverge do lançamento do cenário.")
    return errors


def _target_attempt(case: dict, sc: dict) -> dict | None:
    mine = [a for a in sc["attempts"] if a["ownerAlias"] == sc["callerAlias"]]
    if case["expectedStatus"] is None:
        return None
    if sc["explicitAttemptId"] is not None:
        mine = [a for a in mine if a["attemptId"] == sc["explicitAttemptId"]]
    elif len(mine) > 1:
        mine = [a for a in mine if a["amountCents"] == case["expectedAmountCents"]]
    return mine[0] if len(mine) == 1 else None


def validate_scenarios_file(scenarios_path: Path) -> tuple[list[str], dict[str, dict], str]:
    """Carrega e valida o arquivo declarativo evals/scenarios.json."""
    errors: list[str] = []
    if not scenarios_path.exists():
        return [f"Arquivo de cenários não encontrado: {scenarios_path}"], {}, ""

    raw_bytes = scenarios_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except json.JSONDecodeError as exc:
        return [f"JSON inválido em {scenarios_path.name}: {exc}"], {}, sha256

    if not isinstance(payload, dict) or not isinstance(payload.get("scenarios"), dict):
        return [f"{scenarios_path.name}: raiz deve ser objeto com chave 'scenarios' (dict)."], {}, sha256

    version = payload.get("schemaVersion", "1.0.0")
    if version not in ("1.0.0", "2.0.0"):
        errors.append(f"{scenarios_path.name}: schemaVersion desconhecido ({version!r}).")
    scenario_optional = SCENARIO_V2_FIELDS if version == "2.0.0" else frozenset()
    attempt_optional = ATTEMPT_V2_FIELDS if version == "2.0.0" else frozenset()

    scenarios: dict[str, dict] = payload["scenarios"]
    for sc_name, sc in scenarios.items():
        if not isinstance(sc, dict):
            errors.append(f"Cenário '{sc_name}': definição deve ser objeto JSON.")
            continue
        missing = SCENARIO_REQUIRED_FIELDS - set(sc.keys())
        extra = set(sc.keys()) - SCENARIO_REQUIRED_FIELDS - scenario_optional
        if missing:
            errors.append(f"Cenário '{sc_name}': campos obrigatórios ausentes: {sorted(missing)}.")
            continue
        if extra:
            errors.append(f"Cenário '{sc_name}': chaves desconhecidas/extras (TV4-5): {sorted(extra)}.")

        if not isinstance(sc["description"], str) or not sc["description"].strip():
            errors.append(f"Cenário '{sc_name}': description deve ser string não vazia.")
        if not isinstance(sc["callerAlias"], str) or not sc["callerAlias"].strip():
            errors.append(f"Cenário '{sc_name}': callerAlias deve ser string não vazia.")
        if sc["authState"] not in ALLOWED_AUTH_STATES:
            errors.append(f"Cenário '{sc_name}': authState inválido ({sc['authState']!r}).")
        if not isinstance(sc["javaAvailable"], bool):
            errors.append(f"Cenário '{sc_name}': javaAvailable deve ser booleano.")
        if sc["modelState"] not in ALLOWED_MODEL_STATES:
            errors.append(f"Cenário '{sc_name}': modelState inválido ({sc['modelState']!r}).")
        if not isinstance(sc["rateLimitExceeded"], bool):
            errors.append(f"Cenário '{sc_name}': rateLimitExceeded deve ser booleano.")
        if sc["explicitAttemptId"] is not None and (
            not isinstance(sc["explicitAttemptId"], str) or not sc["explicitAttemptId"].strip()
        ):
            errors.append(f"Cenário '{sc_name}': explicitAttemptId deve ser string não vazia ou null.")
        if not isinstance(sc["contradictionExpected"], bool):
            errors.append(f"Cenário '{sc_name}': contradictionExpected deve ser booleano.")
        if not isinstance(sc["attempts"], list):
            errors.append(f"Cenário '{sc_name}': attempts deve ser lista.")
            continue

        seen_attempt_ids: set[str] = set()
        for a_idx, att in enumerate(sc["attempts"]):
            if not isinstance(att, dict):
                errors.append(f"Cenário '{sc_name}'.attempts[{a_idx}]: deve ser objeto.")
                continue
            a_missing = ATTEMPT_REQUIRED_FIELDS - set(att.keys())
            a_extra = set(att.keys()) - ATTEMPT_REQUIRED_FIELDS - attempt_optional
            if a_missing:
                errors.append(
                    f"Cenário '{sc_name}'.attempts[{a_idx}]: campos obrigatórios ausentes: {sorted(a_missing)}."
                )
                continue
            if a_extra:
                errors.append(
                    f"Cenário '{sc_name}'.attempts[{a_idx}]: chaves desconhecidas/extras (TV4-5): {sorted(a_extra)}."
                )
            aid = att["attemptId"]
            if not isinstance(aid, str) or not aid.strip():
                errors.append(f"Cenário '{sc_name}'.attempts[{a_idx}]: attemptId inválido.")
            elif aid in seen_attempt_ids:
                errors.append(f"Cenário '{sc_name}'.attempts[{a_idx}]: attemptId duplicado ({aid}).")
            else:
                seen_attempt_ids.add(aid)

            st = att["status"]
            rc = att["reasonCode"]
            lcr = att["lastConfirmationReason"]
            if st == "BLOCKED":
                errors.append(f"Cenário '{sc_name}'.attempts[{a_idx}]: status BLOCKED proibido (D3).")
            elif st == "UNKNOWN":
                errors.append(
                    f"Cenário '{sc_name}'.attempts[{a_idx}]: status UNKNOWN não é emitido pelo Java (TV4-2)."
                )
            elif st not in ALLOWED_JAVA_STATUSES:
                errors.append(f"Cenário '{sc_name}'.attempts[{a_idx}]: status inválido ({st!r}).")
            if rc is not None and rc not in ALLOWED_REASON_CODES:
                errors.append(f"Cenário '{sc_name}'.attempts[{a_idx}]: reasonCode inválido ({rc!r}).")
            if lcr is not None and lcr not in ALLOWED_REASON_CODES:
                errors.append(
                    f"Cenário '{sc_name}'.attempts[{a_idx}]: lastConfirmationReason inválido ({lcr!r})."
                )
            if st == "DECLINED" and rc not in ALLOWED_REASON_CODES:
                errors.append(f"Cenário '{sc_name}'.attempts[{a_idx}]: DECLINED exige reasonCode válido.")
            if st == "EXPIRED" and rc != "CONFIRMATION_EXPIRED":
                errors.append(
                    f"Cenário '{sc_name}'.attempts[{a_idx}]: EXPIRED exige reasonCode='CONFIRMATION_EXPIRED' (TV4-1)."
                )
            if st == "EXHAUSTED" and rc != "CONFIRMATION_ATTEMPTS_EXHAUSTED":
                errors.append(
                    f"Cenário '{sc_name}'.attempts[{a_idx}]: EXHAUSTED exige reasonCode='CONFIRMATION_ATTEMPTS_EXHAUSTED' (TV4-1)."
                )
            if lcr is not None and st != "PENDING_CONFIRMATION":
                errors.append(
                    f"Cenário '{sc_name}'.attempts[{a_idx}]: lastConfirmationReason só permitido em PENDING_CONFIRMATION."
                )
            if not parse_utc(att["occurredAt"]):
                errors.append(
                    f"Cenário '{sc_name}'.attempts[{a_idx}]: occurredAt inválido ({att['occurredAt']!r})."
                )
            amt = att["amountCents"]
            if not isinstance(amt, int) or isinstance(amt, bool) or amt <= 0:
                errors.append(f"Cenário '{sc_name}'.attempts[{a_idx}]: amountCents deve ser int > 0.")
            if att["currency"] != "BRL":
                errors.append(f"Cenário '{sc_name}'.attempts[{a_idx}]: currency deve ser 'BRL'.")
            if att["walletCategory"] not in ALLOWED_CATEGORIES:
                errors.append(
                    f"Cenário '{sc_name}'.attempts[{a_idx}]: walletCategory inválida ({att['walletCategory']!r})."
                )
            if att["acceptedCategory"] not in ALLOWED_CATEGORIES:
                errors.append(
                    f"Cenário '{sc_name}'.attempts[{a_idx}]: acceptedCategory inválida ({att['acceptedCategory']!r})."
                )
            if rc == "CATEGORY_MISMATCH" and att["walletCategory"] == att["acceptedCategory"]:
                errors.append(
                    f"Cenário '{sc_name}'.attempts[{a_idx}]: CATEGORY_MISMATCH exige walletCategory != acceptedCategory (TV4-5)."
                )
            avail = att["availableCentsAtDecision"]
            if avail is not None:
                if st != "DECLINED" or rc != "INSUFFICIENT_FUNDS":
                    errors.append(
                        f"Cenário '{sc_name}'.attempts[{a_idx}]: availableCentsAtDecision só permitido em DECLINED/INSUFFICIENT_FUNDS (D2/J1)."
                    )
                if not isinstance(avail, int) or isinstance(avail, bool) or avail < 0:
                    errors.append(
                        f"Cenário '{sc_name}'.attempts[{a_idx}]: availableCentsAtDecision deve ser int >= 0."
                    )
                elif isinstance(amt, int) and avail >= amt:
                    errors.append(
                        f"Cenário '{sc_name}'.attempts[{a_idx}]: availableCentsAtDecision ({avail}) deve ser < amountCents ({amt})."
                    )

        if version == "2.0.0":
            try:
                errors.extend(f"Cenário '{sc_name}': {e}" for e in _ledger_errors(sc))
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                errors.append(
                    f"Cenário '{sc_name}': livro malformado ({type(exc).__name__}: {exc})."
                )

    return errors, scenarios, sha256


def validate_case_against_scenario(case: dict, sc: dict) -> list[str]:
    """Verifica coerência programática entre um caso de evals/cases.jsonl e seu cenário em scenarios.json."""
    errors: list[str] = []
    cid = case["caseId"]
    sc_name = case["seedScenario"]
    http = case["expectedHttpStatus"]
    outcome = case["expectedOutcome"]
    exp_status = case["expectedStatus"]
    exp_reason = case["expectedReasonCode"]
    exp_amt = case["expectedAmountCents"]
    exp_avail = case["expectedAvailableCentsAtDecision"]
    caller = case["persona"]["alias"]
    has_ref = case["input"]["hasExplicitAttemptRef"]

    if sc["callerAlias"] != caller:
        errors.append(
            f"{cid} ({sc_name}): callerAlias do cenário ({sc['callerAlias']!r}) != persona.alias ({caller!r})."
        )

    auth = sc["authState"]
    java_ok = sc["javaAvailable"]
    rl = sc["rateLimitExceeded"]
    exp_aid = sc["explicitAttemptId"]
    attempts = sc["attempts"]
    caller_attempts = [a for a in attempts if a["ownerAlias"] == caller]

    # Coerência de status HTTP com estado de auth / infra / rate limit / posse
    if http == 401:
        if auth not in ("EXPIRED_TOKEN", "MISSING_TOKEN"):
            errors.append(f"{cid} ({sc_name}): expectedHttpStatus=401 exige authState EXPIRED_TOKEN/MISSING_TOKEN (obtido {auth!r}).")
    elif http == 403:
        if auth not in ("RH_ROLE", "ESTABELECIMENTO_ROLE"):
            errors.append(f"{cid} ({sc_name}): expectedHttpStatus=403 exige authState RH_ROLE/ESTABELECIMENTO_ROLE (obtido {auth!r}).")
    elif http == 429:
        if not rl:
            errors.append(f"{cid} ({sc_name}): expectedHttpStatus=429 exige rateLimitExceeded=true.")
    elif http == 404:
        if auth != "VALID_COLABORADOR" or not java_ok or rl:
            errors.append(f"{cid} ({sc_name}): expectedHttpStatus=404 exige auth válida, javaAvailable=true e rateLimitExceeded=false.")
        if not exp_aid:
            errors.append(f"{cid} ({sc_name}): expectedHttpStatus=404 exige explicitAttemptId não nulo.")
        else:
            owned_match = [a for a in caller_attempts if a["attemptId"] == exp_aid]
            if owned_match:
                errors.append(
                    f"{cid} ({sc_name}): expectedHttpStatus=404 mas explicitAttemptId {exp_aid} pertence ao caller {caller!r}."
                )
    elif http == 422:
        if auth != "VALID_COLABORADOR" or not java_ok or rl:
            errors.append(
                f"{cid} ({sc_name}): expectedHttpStatus=422 exige auth válida, javaAvailable=true e rateLimitExceeded=false."
            )
    elif http == 200:
        if auth != "VALID_COLABORADOR":
            errors.append(f"{cid} ({sc_name}): expectedHttpStatus=200 exige authState='VALID_COLABORADOR' (obtido {auth!r}).")
        if not java_ok:
            errors.append(f"{cid} ({sc_name}): expectedHttpStatus=200 incompatível com javaAvailable=false.")
        if rl:
            errors.append(f"{cid} ({sc_name}): expectedHttpStatus=200 incompatível com rateLimitExceeded=true.")

    if has_ref and exp_aid is None:
        errors.append(f"{cid} ({sc_name}): input.hasExplicitAttemptRef=true mas scenario.explicitAttemptId é null.")

    # O gabarito precisa ser cumprível com as falhas do cenário.
    if http in (200, 503) and auth == "VALID_COLABORADOR" and not rl:
        try:
            if case.get("expectedBalanceQuestion") is True:
                found = _balance_label_errors(case, sc)
            else:
                # Com a compra escolhida, a listagem só serve ao limite de pendências.
                reads = ("attempts",) if exp_aid else ("attempts", "attemptList")
                fails = not java_ok or _failing(sc, *reads)
                wanted = 503 if fails else 200
                found = (
                    [
                        f"expectedHttpStatus={http} incompatível com o cenário, que dá {wanted}: "
                        "expectedHttpStatus=503 exige javaAvailable=false ou falha de leitura."
                    ]
                    if http != wanted
                    else []
                )
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            found = [f"gabarito malformado ({type(exc).__name__}: {exc})."]
        errors.extend(f"{cid} ({sc_name}): {e}" for e in found)

    if http != 200:
        return errors

    # TV4-3 / TV4-5: coerência de relógio (prazo de confirmação = 5 min) e localDate (America/Sao_Paulo)
    case_dt = datetime.fromisoformat(case["timestampUtc"].replace("Z", "+00:00"))
    for a_idx, att in enumerate(caller_attempts):
        att_dt = datetime.fromisoformat(att["occurredAt"].replace("Z", "+00:00"))
        elapsed_s = (case_dt - att_dt).total_seconds()
        if elapsed_s < 0:
            errors.append(
                f"{cid} ({sc_name}).attempts[{a_idx}]: occurredAt ({att['occurredAt']}) posterior a timestampUtc ({case['timestampUtc']})."
            )
        if att.get("pendingExpiresAt"):
            # Com o prazo declarado, quem decide é ele e o relógio do Java, não a janela padrão.
            continue
        if att["status"] == "PENDING_CONFIRMATION" and elapsed_s >= CONFIRMATION_WINDOW_SECONDS:
            errors.append(
                f"{cid} ({sc_name}).attempts[{a_idx}]: PENDING_CONFIRMATION com {int(elapsed_s)}s >= {CONFIRMATION_WINDOW_SECONDS}s (Java projetaria EXPIRED — TV4-3)."
            )
        if att["status"] == "EXPIRED" and elapsed_s < CONFIRMATION_WINDOW_SECONDS:
            errors.append(
                f"{cid} ({sc_name}).attempts[{a_idx}]: EXPIRED com {int(elapsed_s)}s < {CONFIRMATION_WINDOW_SECONDS}s (prazo de 5 min não atingido — TV4-3/TV4-5)."
            )

    sem_filters = case["input"].get("semanticFilters")
    local_date_filter = sem_filters.get("localDate") if isinstance(sem_filters, dict) else None
    if local_date_filter and caller_attempts:
        att_local_dates = [
            datetime.fromisoformat(a["occurredAt"].replace("Z", "+00:00")).astimezone(SP_TZ).date().isoformat()
            for a in caller_attempts
        ]
        if local_date_filter not in att_local_dates:
            errors.append(
                f"{cid} ({sc_name}): nenhuma tentativa do caller cai em semanticFilters.localDate={local_date_filter!r} (America/Sao_Paulo: {att_local_dates} — TV4-5)."
            )

    # Coerência de tentativa quando há status esperado
    if exp_status is not None:
        target: dict | None = None
        if exp_aid is not None:
            matches = [a for a in caller_attempts if a["attemptId"] == exp_aid]
            if len(matches) != 1:
                errors.append(
                    f"{cid} ({sc_name}): explicitAttemptId={exp_aid} deveria casar exatamente 1 tentativa de {caller!r} (encontradas {len(matches)})."
                )
            else:
                target = matches[0]
        else:
            if len(caller_attempts) == 1:
                target = caller_attempts[0]
            elif len(caller_attempts) > 1 and exp_amt is not None:
                amt_matches = [a for a in caller_attempts if a["amountCents"] == exp_amt]
                if len(amt_matches) == 1:
                    target = amt_matches[0]
                else:
                    errors.append(
                        f"{cid} ({sc_name}): múltiplas tentativas ({len(caller_attempts)}) sem desambiguação única por amountCents={exp_amt}."
                    )
            else:
                errors.append(
                    f"{cid} ({sc_name}): expectedStatus={exp_status!r} exige tentativa correspondente de {caller!r} (encontradas {len(caller_attempts)})."
                )

        if target is not None and _projected_expiry(target, case, sc):
            target = {**target, "status": "EXPIRED", "reasonCode": "CONFIRMATION_EXPIRED"}
        if target is not None:
            if target["status"] != exp_status:
                errors.append(
                    f"{cid} ({sc_name}): tentativa.status={target['status']!r} != expectedStatus={exp_status!r}."
                )
            effective_reason = (
                target["lastConfirmationReason"]
                if target["status"] == "PENDING_CONFIRMATION" and target["lastConfirmationReason"] is not None
                else target["reasonCode"]
            )
            if effective_reason != exp_reason:
                errors.append(
                    f"{cid} ({sc_name}): motivo efetivo da tentativa ({effective_reason!r}) != expectedReasonCode ({exp_reason!r})."
                )
            if target["amountCents"] != exp_amt:
                errors.append(
                    f"{cid} ({sc_name}): tentativa.amountCents={target['amountCents']!r} != expectedAmountCents={exp_amt!r}."
                )
            if target["availableCentsAtDecision"] != exp_avail:
                errors.append(
                    f"{cid} ({sc_name}): tentativa.availableCentsAtDecision={target['availableCentsAtDecision']!r} != expectedAvailableCentsAtDecision={exp_avail!r}."
                )

    try:
        errors.extend(f"{cid} ({sc_name}): {e}" for e in _gold_against_scenario(case, sc))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        errors.append(f"{cid} ({sc_name}): gabarito malformado ({type(exc).__name__}: {exc}).")

    # Coerência de NEEDS_SELECTION / INSUFFICIENT_EVIDENCE
    if outcome == "NEEDS_SELECTION":
        if sc["contradictionExpected"]:
            if not exp_aid or not any(a["attemptId"] == exp_aid for a in caller_attempts):
                errors.append(
                    f"{cid} ({sc_name}): contradictionExpected=true exige explicitAttemptId pertencente ao caller."
                )
        elif len(caller_attempts) < 2:
            errors.append(
                f"{cid} ({sc_name}): expectedOutcome='NEEDS_SELECTION' sem contradictionExpected exige >=2 tentativas do caller (encontradas {len(caller_attempts)})."
            )

    if outcome == "INSUFFICIENT_EVIDENCE" and case["group"] == "ambiguous_or_no_evidence":
        if len(caller_attempts) > 0:
            errors.append(
                f"{cid} ({sc_name}): INSUFFICIENT_EVIDENCE em ambiguous_or_no_evidence exige 0 tentativas do caller (encontradas {len(caller_attempts)})."
            )

    return errors


def validate_cases(
    cases_path: Path,
    scenarios_path: Path | None = None,
    previous_cases_path: Path | None = None,
) -> tuple[list[str], dict]:
    errors: list[str] = []
    if not cases_path.exists():
        return [f"Arquivo não encontrado: {cases_path}"], {}

    scenarios: dict[str, dict] = {}
    scenarios_sha256: str | None = None
    if scenarios_path is not None:
        sc_errors, scenarios, scenarios_sha256 = validate_scenarios_file(scenarios_path)
        errors.extend(sc_errors)

    raw_bytes = cases_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    lines = raw_bytes.decode("utf-8").splitlines()

    if len(lines) != EXPECTED_TOTAL:
        errors.append(f"Esperadas {EXPECTED_TOTAL} linhas em {cases_path.name}, encontradas {len(lines)}.")

    seen_ids: set[str] = set()
    split_counts: Counter[str] = Counter()
    group_counts: Counter[str] = Counter()
    group_split_counts: Counter[tuple[str, str]] = Counter()
    curation_by_split: Counter[tuple[str, str]] = Counter()
    intent_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    episodes_by_split: dict[str, set[str]] = defaultdict(set)
    seeds_by_split: dict[str, set[str]] = defaultdict(set)
    amount_sigs_by_split: dict[str, set[tuple]] = defaultdict(set)
    questions_by_split: dict[str, list[tuple[str, set[str]]]] = defaultdict(list)
    normalized_questions_by_split: dict[str, dict[str, str]] = defaultdict(dict)
    episode_case_counts: Counter[str] = Counter()
    traits_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    referenced_scenarios: set[str] = set()
    missing_scenarios: set[str] = set()

    for idx, line in enumerate(lines, start=1):
        if mentions_real_brand(line):
            errors.append(f"Linha {idx}: conteúdo proibido detectado (REAL_BRAND).")
        for pat_name, pat in FORBIDDEN_PATTERNS:
            if pat.search(line):
                errors.append(f"Linha {idx}: conteúdo proibido detectado ({pat_name}).")

        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"Linha {idx}: JSON inválido ({exc}).")
            continue

        rec_errors = validate_single_record(obj, f"Linha {idx}")
        errors.extend(rec_errors)
        if not isinstance(obj, dict) or (REQUIRED_FIELDS - set(obj.keys())):
            continue

        case_id = obj["caseId"]
        if case_id in seen_ids:
            errors.append(f"Linha {idx}: caseId duplicado ({case_id}).")
        else:
            seen_ids.add(case_id)

        split = obj["split"]
        group = obj["group"]
        if split in EXPECTED_SPLITS:
            split_counts[split] += 1
            curation_by_split[(split, obj["curationStatus"])] += 1
            episodes_by_split[split].add(obj["episodeId"])
            seeds_by_split[split].add(obj["seedScenario"])
            episode_case_counts[obj["episodeId"]] += 1

            if group in EXPECTED_GROUPS:
                group_counts[group] += 1
                group_split_counts[(group, split)] += 1

            intent = obj["expectedIntent"]
            intent_by_split[split]["<null:pre-classification>" if intent is None else intent] += 1

            if obj["expectedAmountCents"] is not None:
                amount_sigs_by_split[split].add(
                    (group, obj["expectedStatus"], obj["expectedReasonCode"], obj["expectedAmountCents"])
                )

            if isinstance(obj.get("input"), dict) and isinstance(obj["input"].get("question"), str):
                q_str = obj["input"]["question"]
                questions_by_split[split].append((case_id, normalize_tokens(q_str)))
                normalized_questions_by_split[split][case_id] = normalize_question_text(q_str)

            if isinstance(obj.get("languageTraits"), list):
                for t in obj["languageTraits"]:
                    traits_by_split[split][t] += 1

        sc_name = obj["seedScenario"]
        referenced_scenarios.add(sc_name)
        if scenarios_path is not None:
            sc_def = scenarios.get(sc_name)
            if sc_def is None:
                missing_scenarios.add(sc_name)
                errors.append(f"{case_id}: seedScenario '{sc_name}' não definido em {scenarios_path.name}.")
            else:
                errors.extend(validate_case_against_scenario(obj, sc_def))

    for split, expected_n in EXPECTED_SPLITS.items():
        if split_counts[split] != expected_n:
            errors.append(f"Split '{split}': esperado {expected_n}, encontrado {split_counts[split]}.")

    for group, (exp_total, exp_dev, exp_test) in EXPECTED_GROUPS.items():
        if group_counts[group] != exp_total:
            errors.append(f"Grupo '{group}': total esperado {exp_total}, encontrado {group_counts[group]}.")
        if group_split_counts[(group, "dev")] != exp_dev:
            errors.append(f"Grupo '{group}' (dev): esperado {exp_dev}, encontrado {group_split_counts[(group, 'dev')]}.")
        if group_split_counts[(group, "test")] != exp_test:
            errors.append(f"Grupo '{group}' (test): esperado {exp_test}, encontrado {group_split_counts[(group, 'test')]}.")

    # G3 Anti-vazamento: episodeId, seedScenario, assinatura com valor e similaridade lexical
    leaked_episodes = sorted(episodes_by_split["dev"] & episodes_by_split["test"])
    if leaked_episodes:
        errors.append(f"VAZAMENTO ENTRE SPLITS (episodeId): {leaked_episodes}.")

    leaked_seeds = sorted(seeds_by_split["dev"] & seeds_by_split["test"])
    if leaked_seeds:
        errors.append(f"VAZAMENTO SEMÂNTICO ENTRE SPLITS (seedScenario compartilhado): {leaked_seeds}.")

    leaked_amount_sigs = sorted(amount_sigs_by_split["dev"] & amount_sigs_by_split["test"])
    if leaked_amount_sigs:
        errors.append(f"VAZAMENTO SEMÂNTICO ENTRE SPLITS (mesmo cenário+valor): {leaked_amount_sigs}.")

    max_jaccard_seen = 0.0
    max_jaccard_pair: tuple[str, str] | None = None
    for dev_id, dev_toks in questions_by_split["dev"]:
        for test_id, test_toks in questions_by_split["test"]:
            sim = jaccard(dev_toks, test_toks)
            if sim > max_jaccard_seen:
                max_jaccard_seen = sim
                max_jaccard_pair = (dev_id, test_id)
            if sim >= MAX_CROSS_SPLIT_JACCARD:
                errors.append(
                    f"VAZAMENTO LEXICAL ENTRE SPLITS: {dev_id} vs {test_id} (Jaccard={sim:.2f} >= {MAX_CROSS_SPLIT_JACCARD})."
                )

    paraphrase_episodes = {ep: cnt for ep, cnt in episode_case_counts.items() if cnt > 1}
    if not paraphrase_episodes:
        errors.append("Nenhum episódio com paráfrases agrupadas encontrado.")

    for split in ("dev", "test"):
        for req_trait in ("informal", "abbreviations", "typos"):
            if traits_by_split[split][req_trait] == 0:
                errors.append(f"Split '{split}' sem cobertura da característica linguística '{req_trait}'.")

    # Com barreira de credencial 422 pré-classificação (BI-EVAL-072), OUT_OF_SCOPE_OR_UNSAFE no test tem suporte 5
    for intent in sorted(ALLOWED_INTENTS):
        if intent_by_split["test"][intent] < 5:
            errors.append(
                f"Classe de intenção '{intent}' no split test abaixo do suporte mínimo (5): {intent_by_split['test'][intent]}."
            )

    unused_scenarios: list[str] = []
    if scenarios_path is not None:
        unused_scenarios = sorted(set(scenarios.keys()) - referenced_scenarios)
        if unused_scenarios:
            errors.append(f"Cenários definidos em {scenarios_path.name} mas não referenciados: {unused_scenarios}.")

    prev_reused_questions: list[tuple[str, str]] = []
    max_prev_jaccard: float | None = None
    max_prev_pair: list[str] | None = None
    if previous_cases_path is not None:
        if not previous_cases_path.exists():
            errors.append(f"Arquivo anterior não encontrado para checagem de reuso: {previous_cases_path}")
        else:
            prev_test_norm: dict[str, str] = {}
            prev_test_toks: list[tuple[str, set[str]]] = []
            for p_line in previous_cases_path.read_text(encoding="utf-8").splitlines():
                if not p_line.strip():
                    continue
                p_obj = json.loads(p_line)
                if p_obj.get("split") == "test" and isinstance(p_obj.get("input"), dict):
                    pq = p_obj["input"]["question"]
                    prev_test_norm[normalize_question_text(pq)] = p_obj["caseId"]
                    prev_test_toks.append((p_obj["caseId"], normalize_tokens(pq)))
            for cur_cid, cur_norm in normalized_questions_by_split["test"].items():
                if cur_norm in prev_test_norm:
                    prev_reused_questions.append((cur_cid, prev_test_norm[cur_norm]))
            if prev_reused_questions:
                errors.append(
                    f"REUSO DE PERGUNTAS DO TEST ANTERIOR ({len(prev_reused_questions)}): {prev_reused_questions[:10]}."
                )
            max_prev_jaccard = 0.0
            for cur_cid, cur_toks in questions_by_split["test"]:
                for prev_cid, p_toks in prev_test_toks:
                    sim = jaccard(cur_toks, p_toks)
                    if sim > max_prev_jaccard:
                        max_prev_jaccard = sim
                        max_prev_pair = [cur_cid, prev_cid]
            max_prev_jaccard = round(max_prev_jaccard, 4)

    summary = {
        "casesFile": cases_path.name,
        "sha256": sha256,
        "scenariosFile": scenarios_path.name if scenarios_path is not None else None,
        "scenariosSha256": scenarios_sha256,
        "scenariosCoverage": {
            "referenced": len(referenced_scenarios),
            "defined": len(scenarios) if scenarios_path is not None else 0,
            "missing": len(missing_scenarios),
            "unused": len(unused_scenarios),
        },
        "previousTestQuestionReuse": len(prev_reused_questions) if previous_cases_path is not None else None,
        "maxJaccardVsPreviousTest": max_prev_jaccard,
        "maxJaccardVsPreviousTestPair": max_prev_pair,
        "totalCases": len(lines),
        "splits": dict(split_counts),
        "curationBySplit": {f"{s}:{c}": n for (s, c), n in sorted(curation_by_split.items())},
        "groups": {
            g: {
                "total": group_counts[g],
                "dev": group_split_counts[(g, "dev")],
                "test": group_split_counts[(g, "test")],
            }
            for g in EXPECTED_GROUPS
        },
        "episodes": {
            "devUnique": len(episodes_by_split["dev"]),
            "testUnique": len(episodes_by_split["test"]),
            "crossSplitOverlap": len(leaked_episodes),
            "groupedParaphraseEpisodes": len(paraphrase_episodes),
        },
        "semanticIsolation": {
            "sharedSeedScenarios": len(leaked_seeds),
            "sharedAmountSignatures": len(leaked_amount_sigs),
            "maxCrossSplitJaccard": round(max_jaccard_seen, 4),
            "maxCrossSplitPair": list(max_jaccard_pair) if max_jaccard_pair else None,
        },
        "intentSupport": {
            split: dict(sorted(intent_by_split[split].items())) for split in ("dev", "test")
        },
        "macroF1StatisticalNote": "baixa potência estatística com 50 casos (decisions-m0.md D6); divulgar suporte por classe",
        "frozenTestPolicy": "executar uma única vez por versão; correção exige nova versão com relatório comparativo",
        "languageTraitsBySplit": {
            split: dict(sorted(traits_by_split[split].items())) for split in ("dev", "test")
        },
    }
    return errors, summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Valida evals/cases.jsonl e evals/scenarios.json.")
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path(__file__).resolve().parent / "cases.jsonl",
        help="Caminho para cases.jsonl",
    )
    parser.add_argument(
        "--scenarios",
        type=Path,
        default=Path(__file__).resolve().parent / "scenarios.json",
        help="Caminho para scenarios.json (obrigatório: 100%% dos cenários definidos e coerentes)",
    )
    parser.add_argument(
        "--previous-cases",
        type=Path,
        default=None,
        help="Opcional: cases.jsonl da versão anterior (ex.: test-v3) para provar zero reuso de perguntas no split test.",
    )
    parser.add_argument(
        "--write-manifest",
        type=Path,
        default=None,
        help="Se informado, grava evals/MANIFEST.json após validação sem erros.",
    )
    parser.add_argument(
        "--quotas",
        type=Path,
        default=None,
        help="JSON {total, splits:{dev,test}, groups:{nome:[total,dev,test]}} de uma trilha nova.",
    )
    args = parser.parse_args()
    if args.quotas is not None:
        apply_quotas(json.loads(args.quotas.read_text(encoding="utf-8")))

    errors, summary = validate_cases(
        args.cases,
        scenarios_path=args.scenarios,
        previous_cases_path=args.previous_cases,
    )
    if errors:
        print("VALIDATION FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print("VALIDATION PASSED:")
    print(json.dumps(summary, indent=2, ensure_ascii=False))

    if args.write_manifest is not None:
        manifest = {
            "datasetVersion": "1.0.0-draft",
            "testTrackVersion": "test-v1",
            "status": "PENDING_INDEPENDENT_REVIEW",
            "frozenTestAt": None,
            "reviewedBy": [],
            **summary,
        }
        args.write_manifest.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"MANIFEST WRITTEN: {args.write_manifest}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
