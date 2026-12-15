"""Projeção auxiliar da demonstração, independente do ciclo de vida do alerta."""

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictBool, StringConstraints

from app.domain.models import Contract
from app.operations.contract import UNITS
from app.operations.queue import InvalidTransition, ReviewStore, VersionConflict

type ReportClass = Literal["aceitacao", "terminal", "categoria", "cadastro", "acesso", "outros"]
EXCERPTS = "b429ee5b6b5b41dbce3e0b2d998a461fea7485e74a899de5fd9a1a8f0859a5ca"


class Suggestion(Contract):
    report_id: str = Field(pattern=r"^(REP-M6-[0-9]{4}|DEMO-[0-9]+)$")
    alert_id: UUID | None
    suggested_class: ReportClass
    merchant_id: str | None
    needs_unit_confirmation: StrictBool
    candidate_merchant_ids: list[str]


class ReportDecision(Contract):
    version: int = Field(ge=1, strict=True)
    reviewed_class: ReportClass
    merchant_id: str | None = Field(
        description="Unidade original ou candidata confirmada. Nulo mantém a ambiguidade pendente."
    )
    justification: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)
    ]


class ReportAudit(ReportDecision):
    suggested_class: ReportClass
    operator: str
    at: datetime


class Report(Suggestion):
    version: int
    excerpt: str | None
    unit_names: dict[str, str]
    reviews: list[ReportAudit]


class ReportPage(Contract):
    items: list[Report]


def excerpts(path: Path) -> dict[str, str]:
    # Só o mapa canônico gerado dos 66 IDs dev e 3 IDs demo. Nunca texto do JSONL.
    try:
        data = path.with_name("excerpts.json").read_bytes()
    except OSError:
        return {}
    if hashlib.sha256(data).hexdigest() != EXCERPTS:
        return {}
    return dict(json.loads(data))


def load_reports(store: ReviewStore, path: Path) -> dict[str, Report]:
    texts = excerpts(path)
    reports: dict[str, Report] = {}
    for line in path.read_text().splitlines():
        row = Suggestion.model_validate_json(line)
        candidates = row.candidate_merchant_ids
        if (
            row.report_id in reports
            or not set(candidates) <= UNITS.keys()
            or row.needs_unit_confirmation != (row.merchant_id is None)
            or (row.merchant_id is not None and candidates != [row.merchant_id])
            or (row.needs_unit_confirmation and row.alert_id is not None)
        ):
            raise ValueError("Projeção inválida")
        reports[row.report_id] = Report.model_validate(
            {
                **row.model_dump(by_alias=True),
                "excerpt": texts.get(row.report_id),
                "version": 1,
                "reviews": [],
                "unitNames": {mid: UNITS[mid]["name"] for mid in candidates},
            }
        )
    with store.connect() as db:
        for item in db.execute("SELECT * FROM report_reviews ORDER BY version"):
            report = reports.get(item["report_id"])
            if report:
                audit = ReportAudit.model_validate(
                    {k: item[k] for k in ReportAudit.model_fields}, by_name=True
                )
                report.reviews.append(audit)
                report.version = audit.version
                report.needs_unit_confirmation = audit.merchant_id is None
    return reports


def review_report(
    store: ReviewStore, report: Report, decision: ReportDecision, operator: str
) -> Report:
    if decision.version != report.version:
        raise VersionConflict
    mid = decision.merchant_id
    if (mid is None and not report.needs_unit_confirmation) or (
        mid is not None and mid not in report.candidate_merchant_ids
    ):
        raise InvalidTransition
    audit = ReportAudit.model_validate(
        {
            **decision.model_dump(by_alias=True),
            "suggestedClass": report.suggested_class,
            "version": decision.version + 1,
            "operator": operator,
            "at": datetime.now(UTC),
        }
    )
    # A PK decide a corrida entre dois leitores da mesma versão.
    try:
        with store.connect() as db:
            db.execute(
                "INSERT INTO report_reviews VALUES (?,?,?,?,?,?,?,?)",
                (
                    report.report_id,
                    audit.version,
                    audit.suggested_class,
                    audit.reviewed_class,
                    mid,
                    audit.justification,
                    operator,
                    audit.at.isoformat(),
                ),
            )
    except sqlite3.IntegrityError:
        raise VersionConflict from None
    report.reviews.append(audit)
    report.version = audit.version
    report.needs_unit_confirmation = mid is None
    return report
