from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from app.operations.models import MerchantReport, UnitProfile

ReportClass = Literal["aceitacao", "terminal", "categoria", "cadastro", "acesso", "outros"]

_CLASS_PATTERNS: tuple[tuple[ReportClass, re.Pattern[str]], ...] = (
    (
        "categoria",
        re.compile(
            r"\b(?:categoria|alimenta[çc][ãa]o|refei[çc][ãa]o|carteira\s+errada|incompat[ií]vel)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "terminal",
        re.compile(
            r"\b(?:maquininha|terminal|comunica[çc][ãa]o|fora\s+do\s+ar|travou|aproximar|"
            r"erro\s+no\s+caixa|demorou\s+pra\s+responder|sem\s+sinal)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "cadastro",
        re.compile(
            r"\b(?:portas\s+fechadas|fechad[ao]|hor[áa]rio|endere[çc]o|cadastro|mudou\s+de\s+local)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "acesso",
        re.compile(
            r"\b(?:login|senha|acesso|sess[ãa]o|entrar\s+no\s+app|aplicativo\s+n[ãa]o\s+abre)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "aceitacao",
        re.compile(
            r"\b(?:n[ãa]o\s+aceit[a-z]*|recusou\s+o\s+benef[ií]cio|n[ãa]o\s+passa|credenciad[ao])\b",
            re.IGNORECASE,
        ),
    ),
)

_PERIOD_RE = re.compile(
    r"\b(?:de\s+manh[ãa]|pela\s+manh[ãa]|no\s+almo[çc]o|meio[- ]dia|"
    r"fim\s+da\s+tarde|[àa]\s+tarde|[àa]\s+noite|de\s+noite|hoje|ontem|agora\s+h[áa]\s+pouco)\b",
    re.IGNORECASE,
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "ao",
        "as",
        "com",
        "da",
        "das",
        "de",
        "do",
        "dos",
        "e",
        "em",
        "estava",
        "foi",
        "mas",
        "na",
        "no",
        "o",
        "os",
        "para",
        "pra",
        "que",
        "se",
        "um",
        "uma",
    }
)


def _fold_ascii(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _token_set(text: str) -> set[str]:
    folded = _fold_ascii(text)
    return {t for t in _TOKEN_RE.findall(folded) if len(t) >= 3 and t not in _STOPWORDS}


def text_jaccard_similarity(a: str, b: str) -> float:
    sa = _token_set(a)
    sb = _token_set(b)
    if not sa and not sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


@dataclass(frozen=True, slots=True)
class ClassifiedReport:
    report_id: str
    reported_at_utc: datetime
    report_class: ReportClass
    resolved_merchant_id: str | None
    needs_unit_confirmation: bool
    candidate_merchant_ids: tuple[str, ...]
    extracted_location: str | None
    extracted_period: str | None
    support_excerpt: str
    normalized_text: str


@dataclass(frozen=True, slots=True)
class ReportCluster:
    cluster_id: str
    merchant_id: str
    report_class: ReportClass
    window_start_utc: datetime
    window_end_utc: datetime
    report_ids: tuple[str, ...]
    raw_count: int
    effective_distinct_count: int
    duplicate_copies_collapsed: int
    priority_score: float


def classify_report(
    report: MerchantReport,
    units: dict[str, UnitProfile],
) -> ClassifiedReport:
    """Classifica relato sintético, extrai local/período/trecho e detecta unidade ambígua."""
    report_class: ReportClass = "outros"
    for cls, pattern in _CLASS_PATTERNS:
        if pattern.search(report.text):
            report_class = cls
            break

    period_match = _PERIOD_RE.search(report.text)
    extracted_period = period_match.group(0).lower() if period_match else None

    folded_text = _fold_ascii(report.text)
    matched_by_name: list[str] = []
    matched_by_neighborhood: list[str] = []
    extracted_location: str | None = report.neighborhood_hint

    for mid, unit in sorted(units.items()):
        if _fold_ascii(unit.name) in folded_text:
            matched_by_name.append(mid)
            extracted_location = unit.name
        elif report.neighborhood_hint and _fold_ascii(unit.neighborhood) == _fold_ascii(
            report.neighborhood_hint
        ):
            matched_by_neighborhood.append(mid)

    if report.merchant_id and report.merchant_id in units:
        resolved: str | None = report.merchant_id
        needs_confirm = False
        candidates: tuple[str, ...] = (report.merchant_id,)
        extracted_location = units[report.merchant_id].name
    elif len(matched_by_name) == 1:
        resolved = matched_by_name[0]
        needs_confirm = False
        candidates = (matched_by_name[0],)
    elif len(matched_by_name) > 1:
        resolved = None
        needs_confirm = True
        candidates = tuple(matched_by_name[:5])
    elif len(matched_by_neighborhood) == 1:
        resolved = matched_by_neighborhood[0]
        needs_confirm = False
        candidates = (matched_by_neighborhood[0],)
    else:
        resolved = None
        needs_confirm = True
        candidates = tuple(matched_by_neighborhood[:5])

    clean_text = re.sub(r"\s+", " ", report.text.strip())
    support_excerpt = clean_text if len(clean_text) <= 160 else clean_text[:159].rstrip() + "…"

    return ClassifiedReport(
        report_id=report.report_id,
        reported_at_utc=report.reported_at_utc,
        report_class=report_class,
        resolved_merchant_id=resolved,
        needs_unit_confirmation=needs_confirm,
        candidate_merchant_ids=candidates,
        extracted_location=extracted_location,
        extracted_period=extracted_period,
        support_excerpt=support_excerpt,
        normalized_text=_fold_ascii(clean_text),
    )


def cluster_reports(
    classified: Sequence[ClassifiedReport],
    *,
    max_window_hours: int = 72,
    similarity_threshold: float = 0.35,
    duplicate_threshold: float = 0.92,
) -> list[ReportCluster]:
    """Agrupa relatos por unidade, período e similaridade textual; duplicatas NÃO elevam prioridade."""
    by_unit_class: dict[tuple[str, ReportClass], list[ClassifiedReport]] = defaultdict(list)
    for item in classified:
        if item.needs_unit_confirmation or item.resolved_merchant_id is None:
            continue
        by_unit_class[(item.resolved_merchant_id, item.report_class)].append(item)

    clusters: list[ReportCluster] = []
    window_delta = timedelta(hours=max_window_hours)

    for (merchant_id, rclass), items in sorted(by_unit_class.items()):
        ordered = sorted(items, key=lambda x: (x.reported_at_utc, x.report_id))
        groups: list[list[ClassifiedReport]] = []

        for item in ordered:
            placed = False
            for grp in groups:
                last_ts = grp[-1].reported_at_utc
                if item.reported_at_utc - last_ts > window_delta:
                    continue
                if any(
                    text_jaccard_similarity(item.normalized_text, member.normalized_text)
                    >= similarity_threshold
                    for member in grp
                ):
                    grp.append(item)
                    placed = True
                    break
            if not placed:
                groups.append([item])

        for idx, grp in enumerate(groups, start=1):
            distinct_representatives: list[str] = []
            for member in grp:
                if not any(
                    text_jaccard_similarity(member.normalized_text, rep) >= duplicate_threshold
                    for rep in distinct_representatives
                ):
                    distinct_representatives.append(member.normalized_text)
            effective_distinct = len(distinct_representatives)
            raw_count = len(grp)
            duplicates = raw_count - effective_distinct
            # Prioridade depende SOMENTE de relatos distintos (duplicatas NÃO elevam prioridade)
            priority = float(effective_distinct)
            clusters.append(
                ReportCluster(
                    cluster_id=f"cls-{merchant_id[:8]}-{rclass}-{idx}",
                    merchant_id=merchant_id,
                    report_class=rclass,
                    window_start_utc=grp[0].reported_at_utc,
                    window_end_utc=grp[-1].reported_at_utc,
                    report_ids=tuple(m.report_id for m in grp),
                    raw_count=raw_count,
                    effective_distinct_count=effective_distinct,
                    duplicate_copies_collapsed=duplicates,
                    priority_score=priority,
                )
            )
    return clusters
