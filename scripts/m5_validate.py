#!/usr/bin/env python3
"""Validador independente dos arquivos de entrada M5 contra contracts/aggregates.schema.json.

IMPORTANTE: Este validador NUNCA lê nem referencia o arquivo de rótulos de incidentes
(incidents_ground_truth.jsonl), garantindo independência estrutural da camada de entrada.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

REQUIRED_AGG_FIELDS = {
    "schemaVersion",
    "source",
    "merchantId",
    "category",
    "windowStartUtc",
    "windowEndUtc",
    "timezone",
    "approvals",
    "confirmedTechnicalFailures",
    "operationalEligibleAttempts",
    "personalDeclines",
    "categoryDeclines",
    "pendingOrExpiredCount",
    "unknownCauses",
    "lastAggregatedActivityAt",
    "dataCoverageRatio",
    "minDisclosureThreshold",
    "suppressedBelowMinDisclosure",
    "provenance",
}

# Linhas de GET /operacao/agregados do Java. Elas dizem o que a fonte não mede.
JAVA_FIELDS = (
    REQUIRED_AGG_FIELDS - {"schemaVersion", "lastAggregatedActivityAt", "provenance"}
) | {
    "partial",
    "notMeasured",
}
JAVA_NOT_MEASURED = ["confirmedTechnicalFailures", "operationalEligibleAttempts"]

COUNT_FIELDS = (
    "approvals",
    "confirmedTechnicalFailures",
    "operationalEligibleAttempts",
    "personalDeclines",
    "categoryDeclines",
    "pendingOrExpiredCount",
    "unknownCauses",
)

FORBIDDEN_KEYS = {
    "incidentId",
    "incidentType",
    "isPositiveIncident",
    "isIncident",
    "label",
    "ownerId",
    "walletId",
    "attemptId",
    "idempotencyKey",
    "otp",
    "jwt",
}

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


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


WEEKDAY_KEYS = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}


def parse_utc(ts: str) -> datetime:
    if not isinstance(ts, str) or not ts.endswith("Z"):
        raise ValueError(f"Timestamp UTC inválido: {ts!r}")
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def validate_units(units_path: Path) -> tuple[list[str], set[str]]:
    errors: list[str] = []
    merchant_ids: set[str] = set()
    raw = units_path.read_text(encoding="utf-8")
    if mentions_real_brand(raw):
        errors.append("units.json contém referência a marca proibida.")
    units = json.loads(raw)
    if not isinstance(units, list) or len(units) != 60:
        errors.append(
            f"units.json deve conter exatamente 60 unidades (encontradas "
            f"{len(units) if isinstance(units, list) else 'N/A'})."
        )
        return errors, merchant_ids

    for idx, u in enumerate(units):
        bad_keys = FORBIDDEN_KEYS & set(u.keys())
        if bad_keys:
            errors.append(f"units[{idx}]: chaves proibidas encontradas: {sorted(bad_keys)}")
        mid = u.get("merchantId", "")
        if not isinstance(mid, str) or not UUID_RE.match(mid):
            errors.append(f"units[{idx}]: merchantId inválido ({mid!r})")
        else:
            merchant_ids.add(mid)
        if u.get("category") not in ("ALIMENTACAO", "REFEICAO"):
            errors.append(f"units[{idx}]: categoria inválida ({u.get('category')!r})")
        if not isinstance(u.get("openedAt"), str):
            errors.append(f"units[{idx}]: openedAt ausente")
        oh = u.get("openingHours")
        if not isinstance(oh, dict) or set(oh.keys()) != WEEKDAY_KEYS:
            errors.append(f"units[{idx}]: openingHours deve conter exatamente mon..sun")

    if len(merchant_ids) != 60:
        errors.append(
            f"units.json: merchantIds devem ser 60 únicos (encontrados {len(merchant_ids)})."
        )
    return errors, merchant_ids


def validate_aggregates(
    agg_path: Path, known_merchants: set[str], *, java: bool = False
) -> tuple[list[str], dict[str, int]]:
    """`java` valida linhas de /operacao/agregados. O lote M5 continua só com SYNTHETIC."""
    source = "JAVA" if java else "SYNTHETIC"
    errors: list[str] = []
    stats = {"rows": 0, "suppressed": 0, "zeroEvent": 0, "disclosed": 0}

    with agg_path.open("r", encoding="utf-8") as fp:
        for line_no, line in enumerate(fp, start=1):
            if not line.strip():
                continue
            stats["rows"] += 1
            if mentions_real_brand(line):
                errors.append(f"{agg_path.name}:{line_no}: marca proibida detectada.")
            row = json.loads(line)
            keys = set(row.keys())
            required = JAVA_FIELDS if java else REQUIRED_AGG_FIELDS
            if keys != required:
                missing = sorted(required - keys)
                extra = sorted(keys - required)
                errors.append(
                    f"{agg_path.name}:{line_no}: schema mismatch missing={missing} extra={extra}"
                )
                continue

            if java and (
                row["notMeasured"] != JAVA_NOT_MEASURED
                or any(row[f] is not None for f in JAVA_NOT_MEASURED)
            ):
                errors.append(f"{agg_path.name}:{line_no}: campo não medido deve ser null")
                continue
            if java and not isinstance(row["partial"], bool):
                errors.append(f"{agg_path.name}:{line_no}: partial deve ser bool")
            if not java and row["schemaVersion"] != "1.0.0":
                errors.append(
                    f"{agg_path.name}:{line_no}: schemaVersion inválido ({row['schemaVersion']!r})"
                )
            if row["source"] != source:
                errors.append(
                    f"{agg_path.name}:{line_no}: source deve ser {source} ({row['source']!r})"
                )
            if row["merchantId"] not in known_merchants:
                errors.append(f"{agg_path.name}:{line_no}: merchantId desconhecido")
            if row["category"] not in ("ALIMENTACAO", "REFEICAO"):
                errors.append(f"{agg_path.name}:{line_no}: category inválida")
            if row["timezone"] != "America/Sao_Paulo":
                errors.append(f"{agg_path.name}:{line_no}: timezone inválido")
            if row["minDisclosureThreshold"] != 5:
                errors.append(f"{agg_path.name}:{line_no}: minDisclosureThreshold deve ser 5")

            try:
                ws = parse_utc(row["windowStartUtc"])
                we = parse_utc(row["windowEndUtc"])
                if we - ws != timedelta(hours=1):
                    errors.append(f"{agg_path.name}:{line_no}: janela deve ter exatamente 1h")
            except ValueError as exc:
                errors.append(f"{agg_path.name}:{line_no}: {exc}")

            suppressed = row["suppressedBelowMinDisclosure"]
            if suppressed is True:
                stats["suppressed"] += 1
                for f in COUNT_FIELDS:
                    if row[f] is not None:
                        errors.append(
                            f"{agg_path.name}:{line_no}: campo {f} deve ser "
                            f"null quando suprimido (k=5)"
                        )
                if row.get("lastAggregatedActivityAt") is not None:
                    errors.append(
                        f"{agg_path.name}:{line_no}: "
                        f"lastAggregatedActivityAt deve ser null quando suprimido"
                    )
            elif suppressed is False:
                measured = [f for f in COUNT_FIELDS if not (java and f in JAVA_NOT_MEASURED)]
                vals = [row[f] for f in measured]
                if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in vals):
                    errors.append(
                        f"{agg_path.name}:{line_no}: contagens devem ser "
                        f"inteiros >= 0 quando não suprimido"
                    )
                    continue
                if not java and (
                    row["operationalEligibleAttempts"]
                    != row["approvals"] + row["confirmedTechnicalFailures"]
                ):
                    errors.append(
                        f"{agg_path.name}:{line_no}: operationalEligibleAttempts != "
                        f"approvals + confirmedTechnicalFailures"
                    )
                total_events = sum(row[f] for f in measured if f != "operationalEligibleAttempts")
                if 1 <= total_events < 5:
                    errors.append(
                        f"{agg_path.name}:{line_no}: violação de k=5! "
                        f"totalEvents={total_events} não foi suprimido"
                    )
                elif total_events == 0:
                    stats["zeroEvent"] += 1
                else:
                    stats["disclosed"] += 1
            else:
                errors.append(
                    f"{agg_path.name}:{line_no}: suppressedBelowMinDisclosure deve ser bool"
                )

            if len(errors) >= 20:
                break

    return errors, stats


def validate_reports(
    reports_path: Path, known_merchants: set[str]
) -> tuple[list[str], dict[str, int]]:
    errors: list[str] = []
    stats = {"rows": 0, "withMerchant": 0, "withoutMerchant": 0, "duplicateTexts": 0}
    seen_texts: dict[str, int] = {}

    with reports_path.open("r", encoding="utf-8") as fp:
        for line_no, line in enumerate(fp, start=1):
            if not line.strip():
                continue
            stats["rows"] += 1
            if mentions_real_brand(line):
                errors.append(f"reports.jsonl:{line_no}: marca proibida detectada.")
            row = json.loads(line)
            bad_keys = FORBIDDEN_KEYS & set(row.keys())
            if bad_keys:
                errors.append(
                    f"reports.jsonl:{line_no}: chaves proibidas encontradas: {sorted(bad_keys)}"
                )
            mid = row.get("merchantId")
            if mid is None:
                stats["withoutMerchant"] += 1
            elif mid in known_merchants:
                stats["withMerchant"] += 1
            else:
                errors.append(f"reports.jsonl:{line_no}: merchantId desconhecido ({mid!r})")
            txt = row.get("text", "")
            seen_texts[txt] = seen_texts.get(txt, 0) + 1

    stats["duplicateTexts"] = sum(c - 1 for c in seen_texts.values() if c > 1)
    return errors, stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Valida arquivos de entrada M5 contra o contrato.")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--aggregates-file", default="aggregates.jsonl")
    args = parser.parse_args()

    units_errors, merchants = validate_units(args.data_dir / "units.json")
    agg_errors, agg_stats = validate_aggregates(args.data_dir / args.aggregates_file, merchants)
    rep_errors, rep_stats = validate_reports(args.data_dir / "reports.jsonl", merchants)

    all_errors = units_errors + agg_errors + rep_errors
    if all_errors:
        print("M5 VALIDATION FAILED:")
        for e in all_errors:
            print(f"  - {e}")
        return 1

    print(
        json.dumps(
            {
                "status": "PASSED",
                "units": len(merchants),
                "aggregates": agg_stats,
                "reports": rep_stats,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
