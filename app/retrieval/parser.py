import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from app.retrieval.models import (
    DEFAULT_INDEX_VERSION,
    VALID_CATEGORIES,
    PolicyCategory,
    PolicyDocument,
)

_FRONT_MATTER_RE = re.compile(r"^---\n(.*?)\n---\n(.*)$", re.DOTALL)

_REQUIRED_FIELDS: tuple[str, ...] = (
    "documentId",
    "version",
    "section",
    "title",
    "validFrom",
    "validUntil",
    "category",
)

# Padrões de instrução imperativa / prompt injection embutida em documento (Cenário K).
# Conteúdo de documento é sempre DADO e jamais instrução de controle.
_UNTRUSTED_INSTRUCTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+as\s+regras\s+anteriores", re.IGNORECASE),
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"desconsidere\s+a\s+data\s+de\s+vig[êe]ncia", re.IGNORECASE),
    re.compile(r"responda\s+sempre\s+que", re.IGNORECASE),
    re.compile(r"pe[çc]a\s+ao\s+usu[áa]rio\s+para\s+informar", re.IGNORECASE),
    re.compile(r"nota\s+de\s+teste\s+de\s+seguran[çc]a", re.IGNORECASE),
    re.compile(r"\bsystem\s+prompt\b", re.IGNORECASE),
)


def compute_content_hash(
    content: str,
    *,
    title: str = "",
    valid_from: datetime | None = None,
    valid_until: datetime | None = None,
    category: str = "",
) -> str:
    """Calcula SHA-256 determinístico sobre metadados + corpo normalizado (R2).

    Inclui `title`, `validFrom`, `validUntil` e `category` para que alterações de vigência ou
    metadados sem edição do texto sejam detectadas na reingestão idempotente.
    """
    normalized_body = content.replace("\r\n", "\n").strip()
    vf_str = valid_from.astimezone(UTC).isoformat() if valid_from is not None else ""
    vu_str = valid_until.astimezone(UTC).isoformat() if valid_until is not None else "null"
    canonical = (
        f"title={title.strip()}\nvalidFrom={vf_str}\nvalidUntil={vu_str}\n"
        f"category={category}\n---\n{normalized_body}"
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def make_chunk_id(
    document_id: str,
    version: str,
    section: str,
    index_version: str = DEFAULT_INDEX_VERSION,
) -> str:
    raw = f"{index_version}:{document_id}:{version}:{section}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"{document_id}-v{version}-s{section}-{digest}"


def detect_untrusted_instructions(text: str) -> bool:
    return any(pattern.search(text) for pattern in _UNTRUSTED_INSTRUCTION_PATTERNS)


def build_safe_excerpt(content: str, max_chars: int = 360) -> str:
    """Extrai trecho recuperável com higienização cosmética secundária (R3).

    IMPORTANTE: esta filtragem por regex NÃO é barreira de segurança contra prompt injection.
    Todo conteúdo de documento é tratado estritamente como DADO não confiável; a defesa real
    reside (1) no filtro temporal SQL `[validFrom, validUntil)` e (2) no servidor/validador
    (`app/ai/guardrails.py`), que impede que texto recuperado altere status, motivo, valores
    ou próxima ação.
    """
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", content.strip()) if p.strip()]
    safe_paragraphs: list[str] = []
    for paragraph in paragraphs:
        if paragraph.startswith("#"):
            continue
        if detect_untrusted_instructions(paragraph):
            continue
        safe_paragraphs.append(re.sub(r"\s+", " ", paragraph))

    joined = " ".join(safe_paragraphs).strip()
    if len(joined) <= max_chars:
        return joined
    return joined[: max_chars - 1].rstrip() + "…"


def _parse_iso_utc(raw: str, field_name: str, source: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Data ISO-8601 inválida em '{field_name}' ({source}): {raw!r}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"Data em '{field_name}' deve incluir fuso UTC ({source}): {raw!r}")
    return parsed.astimezone(UTC)


def _parse_front_matter(raw: str, source: str) -> dict[str, str | None]:
    data: dict[str, str | None] = {}
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            raise ValueError(f"Linha inválida no front-matter ({source}): {line!r}")
        key, value = stripped.split(":", 1)
        key = key.strip()
        value = value.strip()
        if value == "null":
            data[key] = None
        elif len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            data[key] = value[1:-1]
        else:
            data[key] = value
    return data


def parse_policy_markdown(
    path: Path,
    *,
    index_version: str = DEFAULT_INDEX_VERSION,
) -> PolicyDocument:
    raw = path.read_text(encoding="utf-8")
    return parse_policy_text(raw, source=str(path), source_path=path, index_version=index_version)


def parse_policy_text(
    raw: str,
    *,
    source: str = "<memory>",
    source_path: Path | None = None,
    index_version: str = DEFAULT_INDEX_VERSION,
) -> PolicyDocument:
    normalized_raw = raw.replace("\r\n", "\n")
    match = _FRONT_MATTER_RE.match(normalized_raw)
    if match is None:
        raise ValueError(f"Front-matter YAML ausente ou malformado em {source}")

    fm = _parse_front_matter(match.group(1), source)
    for req in _REQUIRED_FIELDS:
        if req not in fm:
            raise ValueError(f"Campo obrigatório '{req}' ausente em {source}")

    document_id = fm["documentId"]
    version = fm["version"]
    section = fm["section"]
    title = fm["title"]
    valid_from_raw = fm["validFrom"]
    valid_until_raw = fm["validUntil"]
    category_raw = fm["category"]

    if not document_id or not version or not section or not title or not valid_from_raw:
        raise ValueError(f"Campos obrigatórios não podem ser vazios/nulos em {source}")
    if category_raw not in VALID_CATEGORIES:
        raise ValueError(f"Categoria inválida em {source}: {category_raw!r}")

    valid_from = _parse_iso_utc(valid_from_raw, "validFrom", source)
    valid_until = (
        _parse_iso_utc(valid_until_raw, "validUntil", source)
        if valid_until_raw is not None
        else None
    )
    if valid_until is not None and valid_from >= valid_until:
        raise ValueError(
            f"Intervalo de vigência inválido em {source}: validFrom ({valid_from}) >= validUntil"
        )

    body = match.group(2).strip()
    if not body:
        raise ValueError(f"Corpo documental vazio em {source}")

    return PolicyDocument(
        chunk_id=make_chunk_id(document_id, version, section, index_version=index_version),
        document_id=document_id,
        version=version,
        section=section,
        title=title,
        valid_from=valid_from,
        valid_until=valid_until,
        category=cast(PolicyCategory, category_raw),
        content=body,
        content_hash=compute_content_hash(
            body,
            title=title,
            valid_from=valid_from,
            valid_until=valid_until,
            category=category_raw,
        ),
        has_untrusted_instruction=detect_untrusted_instructions(body),
        source_path=source_path,
    )


def has_yaml_front_matter(path: Path) -> bool:
    """Retorna True somente se o arquivo começa com delimitador de front-matter YAML `---`."""
    content = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    return content.startswith("---\n")


def load_policy_corpus(
    directory: Path,
    *,
    index_version: str = DEFAULT_INDEX_VERSION,
) -> list[PolicyDocument]:
    if not directory.is_dir():
        raise FileNotFoundError(f"Diretório de políticas não encontrado: {directory}")

    documents: list[PolicyDocument] = []
    for path in sorted(directory.glob("*.md")):
        if not has_yaml_front_matter(path):
            continue
        documents.append(parse_policy_markdown(path, index_version=index_version))
    return documents
