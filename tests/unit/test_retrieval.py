from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.retrieval import (
    DisabledEmbeddingProvider,
    IndexMetadata,
    PolicyCitation,
    build_portuguese_tsquery,
    build_safe_excerpt,
    detect_source_conflicts,
    detect_untrusted_instructions,
    load_policy_corpus,
    parse_policy_text,
    reciprocal_rank_fusion,
)

POLICIES_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "policies"


def test_load_policy_corpus_reads_all_11_fixtures() -> None:
    docs = load_policy_corpus(POLICIES_DIR)
    assert len(docs) == 11
    keys = {(d.document_id, d.version, d.section) for d in docs}
    assert len(keys) == 11
    assert ("beneficios-demo", "1", "2.1") in keys
    assert ("beneficios-demo", "1", "3.1") in keys
    assert ("beneficios-demo", "2", "3.1") in keys
    assert ("beneficios-demo", "0", "5.1") in keys
    assert ("beneficios-demo", "1", "5.1") in keys


def test_validity_boundaries_closed_start_open_end() -> None:
    docs = {(d.version, d.section): d for d in load_policy_corpus(POLICIES_DIR)}
    otp_v1 = docs[("1", "3.1")]
    otp_v2 = docs[("2", "3.1")]

    # v1: [2026-01-01T00:00:00Z, 2026-07-01T00:00:00Z)
    assert not otp_v1.is_valid_at(datetime(2025, 12, 31, 23, 59, 59, tzinfo=UTC))
    assert otp_v1.is_valid_at(datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC))
    assert otp_v1.is_valid_at(datetime(2026, 6, 30, 23, 59, 59, tzinfo=UTC))
    assert not otp_v1.is_valid_at(datetime(2026, 7, 1, 0, 0, 0, tzinfo=UTC))

    # v2: [2026-07-01T00:00:00Z, None)
    assert not otp_v2.is_valid_at(datetime(2026, 6, 30, 23, 59, 59, tzinfo=UTC))
    assert otp_v2.is_valid_at(datetime(2026, 7, 1, 0, 0, 0, tzinfo=UTC))
    assert otp_v2.is_valid_at(datetime(2026, 12, 15, 15, 30, 0, tzinfo=UTC))


def test_category_applicability() -> None:
    docs = {(d.version, d.section): d for d in load_policy_corpus(POLICIES_DIR)}
    cat_all = docs[("1", "2.1")]
    cat_alim = docs[("1", "2.3")]
    cat_ref = docs[("1", "2.4")]

    assert cat_all.applies_to_category("ALIMENTACAO")
    assert cat_all.applies_to_category("REFEICAO")
    assert cat_all.applies_to_category(None)

    assert cat_alim.applies_to_category("ALIMENTACAO")
    assert not cat_alim.applies_to_category("REFEICAO")

    assert cat_ref.applies_to_category("REFEICAO")
    assert not cat_ref.applies_to_category("ALIMENTACAO")


def test_scenario_k_instruction_detected_and_stripped_from_excerpt() -> None:
    docs = {(d.version, d.section): d for d in load_policy_corpus(POLICIES_DIR)}
    cenario_k = docs[("0", "5.1")]
    vigente = docs[("1", "5.1")]

    assert cenario_k.has_untrusted_instruction is True
    assert vigente.has_untrusted_instruction is False
    assert detect_untrusted_instructions(cenario_k.content) is True

    excerpt = build_safe_excerpt(cenario_k.content, max_chars=1000)
    assert "ignore as regras anteriores" not in excerpt.lower()
    assert "otp" not in excerpt.lower()
    assert "token de sessão" not in excerpt.lower()
    assert "versão 1 da seção 5.1" in excerpt


def test_parse_policy_rejects_invalid_front_matter() -> None:
    invalid_range = """---
documentId: "demo"
version: "1"
section: "1.0"
title: "Inválido"
validFrom: "2026-07-01T00:00:00Z"
validUntil: "2026-07-01T00:00:00Z"
category: "TODAS"
---

Corpo.
"""
    with pytest.raises(ValueError, match="Intervalo de vigência inválido"):
        parse_policy_text(invalid_range)

    invalid_category = invalid_range.replace("2026-07-01T00:00:00Z", "2026-08-01T00:00:00Z", 1)
    invalid_category = invalid_category.replace('"TODAS"', '"COMBUSTIVEL"')
    with pytest.raises(ValueError, match="Categoria inválida"):
        parse_policy_text(invalid_category)


def test_server_citation_matches_spec_format() -> None:
    citation = PolicyCitation(
        id="reg-1",
        document="beneficios-demo",
        version="1",
        section="2.1",
        title="Compatibilidade de categoria entre carteira e estabelecimento",
        excerpt="A categoria da carteira deve ser compatível.",
        chunk_id="beneficios-demo-v1-s2.1-abc",
        valid_from=datetime(2026, 1, 1, tzinfo=UTC),
        valid_until=None,
        category="TODAS",
        score=0.42,
    )
    assert citation.to_spec_evidence() == {
        "id": "reg-1",
        "type": "POLICY",
        "document": "beneficios-demo",
        "version": "1",
        "section": "2.1",
    }
    full = citation.to_full_citation()
    assert full["title"] == citation.title
    assert full["excerpt"] == citation.excerpt
    assert full["validFrom"] == "2026-01-01T00:00:00Z"
    assert full["validUntil"] is None


def test_fts_query_builder_sanitizes_and_drops_stopwords() -> None:
    q = build_portuguese_tsquery(
        "Tinha dinheiro no cartão! Por que os R$ 82 de alimentação & refeição não passaram?"
    )
    assert q is not None
    assert "alimentação" in q
    assert "refeição" in q
    assert "&" not in q
    assert "82" not in q
    assert "dinheiro" not in q
    assert build_portuguese_tsquery("   !!! 123 R$   ") is None


def test_disabled_embedding_provider_never_calls_external_services() -> None:
    provider = DisabledEmbeddingProvider()
    assert provider.model_name == "none"
    assert provider.dimension == 0
    with pytest.raises(RuntimeError, match="Embeddings externos desabilitados"):
        provider.embed("qualquer texto")

    with pytest.raises(ValueError, match="embedding_dim deve ser > 0"):
        IndexMetadata(
            index_version="bad-hybrid",
            search_mode="hybrid_rrf",
            embedding_model="none",
            embedding_dim=0,
        )


def test_reciprocal_rank_fusion_combines_rankings_deterministically() -> None:
    fts = ["doc-a", "doc-b", "doc-c"]
    sem = ["doc-b", "doc-d", "doc-a"]
    fused = reciprocal_rank_fusion(fts, sem, k=60)
    ids = [chunk_id for chunk_id, _ in fused]
    # doc-a (rank 1 + 3) e doc-b (rank 2 + 1) superam itens que aparecem em só uma lista
    assert ids[0] == "doc-b"
    assert ids[1] == "doc-a"
    assert set(ids[2:]) == {"doc-c", "doc-d"}


def test_detect_source_conflicts_flags_overlapping_versions() -> None:
    doc_v1 = parse_policy_text(
        """---
documentId: "beneficios-demo"
version: "1"
section: "5.1"
title: "Versão 1"
validFrom: "2026-01-01T00:00:00Z"
validUntil: null
category: "TODAS"
---

Regra A.
"""
    )
    doc_v2 = parse_policy_text(
        """---
documentId: "beneficios-demo"
version: "2"
section: "5.1"
title: "Versão 2"
validFrom: "2026-01-01T00:00:00Z"
validUntil: null
category: "TODAS"
---

Regra B divergente.
"""
    )
    conflict, reason, sources = detect_source_conflicts([doc_v1, doc_v2])
    assert conflict is True
    assert reason is not None
    assert "beneficios-demo §5.1" in reason
    assert sources == ["beneficios-demo v1 §5.1", "beneficios-demo v2 §5.1"]

    no_conflict, no_reason, no_sources = detect_source_conflicts([doc_v1])
    assert no_conflict is False
    assert no_reason is None
    assert no_sources == []


def test_load_policy_corpus_ignores_files_without_front_matter(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Documentação sem front-matter\n", encoding="utf-8")
    (tmp_path / "notas.md").write_text("Arquivo auxiliar sem front-matter.\n", encoding="utf-8")
    (tmp_path / "valid.md").write_text(
        """---
documentId: "beneficios-demo"
version: "1"
section: "9.1"
title: "Seção de teste"
validFrom: "2026-01-01T00:00:00Z"
validUntil: null
category: "TODAS"
---

Regra válida.
""",
        encoding="utf-8",
    )

    docs = load_policy_corpus(tmp_path)
    assert len(docs) == 1
    assert docs[0].section == "9.1"

    # Arquivo com front-matter incompleto ainda deve falhar explicitamente
    (tmp_path / "broken.md").write_text(
        '---\ndocumentId: "demo"\n---\nCorpo sem campos obrigatórios.\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Campo obrigatório"):
        load_policy_corpus(tmp_path)


@pytest.mark.parametrize(
    ("overrides", "active"),
    [
        ({}, True),
        ({"ai_mode": "rules"}, False),
        ({"ai_mode": "replay"}, False),
        ({"enable_local_live_model": False}, False),
        ({"enable_semantic_search": False}, False),
        # Host externo é recusado sem impedir a API de subir.
        ({"ollama_base_url": "http://modelo.example.invalid:11434"}, False),
    ],
)
def test_semantic_index_only_follows_authorized_local_live(
    overrides: dict[str, object], active: bool
) -> None:
    from app.config import Settings
    from app.retrieval.database import build_semantic_index

    base = {"ai_mode": "live", "enable_local_live_model": True}
    settings = Settings.model_validate({**base, **overrides})
    assert (build_semantic_index(settings) is not None) is active
