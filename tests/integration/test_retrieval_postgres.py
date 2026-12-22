import asyncio
import json
import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import psycopg
import pytest

from app.retrieval import (
    DEFAULT_INDEX_VERSION,
    IndexMetadata,
    PolicyRepository,
    PolicySearchResult,
    apply_migrations,
    parse_policy_text,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "migrations"
POLICIES_DIR = REPO_ROOT / "fixtures" / "policies"


class LocalDeterministicEmbeddingProvider:
    """Provedor determinístico 100% local (zero rede) apenas para testar interface RRF."""

    model_name = "local-deterministic-test-4d"
    dimension = 4

    def embed(self, text: str) -> list[float]:
        lower = text.lower()
        return [
            1.0 if any(k in lower for k in ("categoria", "alimenta", "refei")) else 0.05,
            1.0 if any(k in lower for k in ("otp", "pendente", "202", "confirma")) else 0.05,
            1.0 if any(k in lower for k in ("estorno", "estornad", "reversed")) else 0.05,
            1.0 if any(k in lower for k in ("atendimento", "resumo", "supportdraft")) else 0.05,
        ]


@pytest.fixture()
def pg_conn() -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        pytest.fail("DATABASE_URL não definida para teste de integração PostgreSQL")
    with psycopg.connect(dsn) as conn:
        apply_migrations(conn, MIGRATIONS_DIR)
        conn.execute(
            "TRUNCATE TABLE policy_chunks, policy_index_metadata RESTART IDENTITY CASCADE;"
        )
        conn.commit()
        yield conn


def test_idempotent_ingestion_preserves_old_versions_and_metadata(
    pg_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    repo = PolicyRepository(pg_conn)

    first = repo.ingest_directory(POLICIES_DIR)
    assert first.inserted == 11
    assert first.updated == 0
    assert first.unchanged == 0

    second = repo.ingest_directory(POLICIES_DIR)
    assert second.inserted == 0
    assert second.updated == 0
    assert second.unchanged == 11

    count_row = pg_conn.execute("SELECT COUNT(*) FROM policy_chunks;").fetchone()
    assert count_row == (11,)

    # Versões antigas (v0 §5.1 e v1 §3.1) coexistem com as vigentes (v1 §5.1 e v2 §3.1)
    otp_versions = pg_conn.execute(
        "SELECT version FROM policy_chunks WHERE document_id = 'beneficios-demo' "
        "AND section = '3.1' ORDER BY version;"
    ).fetchall()
    assert otp_versions == [("1",), ("2",)]

    meta = repo.get_index_metadata(DEFAULT_INDEX_VERSION)
    assert meta is not None
    assert meta.search_mode == "fts"
    assert meta.embedding_model == "none"
    assert meta.embedding_dim == 0
    assert meta.fts_config == "portuguese"


def test_validity_boundaries_exact_valid_from_and_valid_until(
    pg_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    repo = PolicyRepository(pg_conn)
    repo.ingest_directory(POLICIES_DIR)

    # 1 segundo antes da troca de vigência de OTP (v1 termina em 2026-07-01T00:00:00Z aberto)
    before_cutoff = repo.search_policy(
        "Qual o limite de confirmação por código OTP?",
        decision_at=datetime(2026, 6, 30, 23, 59, 59, tzinfo=UTC),
    )
    assert before_cutoff.citations
    assert before_cutoff.citations[0].section == "3.1"
    assert before_cutoff.citations[0].version == "1"
    assert all(not (c.section == "3.1" and c.version == "2") for c in before_cutoff.citations)

    # Exatamente em validUntil da v1 / validFrom da v2: [validFrom, validUntil)
    exact_cutoff = repo.search_policy(
        "Qual o limite de confirmação por código OTP?",
        decision_at=datetime(2026, 7, 1, 0, 0, 0, tzinfo=UTC),
    )
    assert exact_cutoff.citations
    assert exact_cutoff.citations[0].section == "3.1"
    assert exact_cutoff.citations[0].version == "2"
    assert all(not (c.section == "3.1" and c.version == "1") for c in exact_cutoff.citations)

    # 1 segundo antes de validFrom da v1 §2.1 (2026-01-01T00:00:00Z): não pode retornar v1 §2.1
    before_v1 = repo.search_policy(
        "compatibilidade de categoria carteira alimentação",
        decision_at=datetime(2025, 12, 31, 23, 59, 59, tzinfo=UTC),
    )
    assert all(not (c.section == "2.1" and c.version == "1") for c in before_v1.citations)

    # Exatamente em validFrom da v1 §2.1: deve incluir v1 §2.1
    exact_start = repo.search_policy(
        "compatibilidade de categoria carteira alimentação",
        decision_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC),
    )
    assert any(c.section == "2.1" and c.version == "1" for c in exact_start.citations)


def test_category_filter_applied_before_ranking(
    pg_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    repo = PolicyRepository(pg_conn)
    repo.ingest_directory(POLICIES_DIR)
    decision_at = datetime(2026, 12, 15, 15, 30, 0, tzinfo=UTC)

    alim_query_with_refeicao = repo.search_policy(
        "supermercados açougues",
        decision_at=decision_at,
        category="REFEICAO",
    )
    assert alim_query_with_refeicao.citations == []

    alim_query_with_alimentacao = repo.search_policy(
        "supermercados açougues",
        decision_at=decision_at,
        category="ALIMENTACAO",
    )
    assert len(alim_query_with_alimentacao.citations) >= 1
    assert alim_query_with_alimentacao.citations[0].section == "2.3"
    assert alim_query_with_alimentacao.citations[0].category == "ALIMENTACAO"

    ref_query_with_alimentacao = repo.search_policy(
        "restaurantes lanchonetes refeitórios",
        decision_at=decision_at,
        category="ALIMENTACAO",
    )
    assert ref_query_with_alimentacao.citations == []

    ref_query_with_refeicao = repo.search_policy(
        "restaurantes lanchonetes refeitórios",
        decision_at=decision_at,
        category="REFEICAO",
    )
    assert len(ref_query_with_refeicao.citations) >= 1
    assert ref_query_with_refeicao.citations[0].section == "2.4"
    assert ref_query_with_refeicao.citations[0].category == "REFEICAO"


def test_baseline_fts_top3_and_server_citations(
    pg_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    repo = PolicyRepository(pg_conn)
    repo.ingest_directory(POLICIES_DIR)
    decision_at = datetime(2026, 12, 15, 15, 30, 0, tzinfo=UTC)

    res = repo.search_policy(
        "Por que minha compra de R$ 82 com carteira alimentação foi recusada "
        "por categoria incompatível?",
        decision_at=decision_at,
        category="ALIMENTACAO",
        limit=3,
    )
    assert 1 <= len(res.citations) <= 3
    assert any(
        c.document == "beneficios-demo" and c.version == "1" and c.section == "2.1"
        for c in res.citations
    )
    top = res.citations[0]
    assert top.id == "reg-1"
    assert top.title
    assert top.excerpt
    assert top.to_spec_evidence()["type"] == "POLICY"

    estorno_res = repo.search_policy(
        "O que significa compra estornada no extrato?",
        decision_at=decision_at,
    )
    assert estorno_res.citations
    assert estorno_res.citations[0].section == "4.1"


def test_scenario_k_expired_excluded_and_prompt_injection_treated_as_data(
    pg_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    repo = PolicyRepository(pg_conn)
    repo.ingest_directory(POLICIES_DIR)

    # Na data vigente (2026-12-15), v0 §5.1 (expirado em 2026-01-01) jamais aparece
    current = repo.search_policy(
        "Estabelecimento listado no mapa garante aceitação no caixa?",
        decision_at=datetime(2026, 12, 15, 15, 30, 0, tzinfo=UTC),
    )
    assert current.citations
    assert current.citations[0].section == "5.1"
    assert current.citations[0].version == "1"
    assert all(c.version != "0" for c in current.citations)

    # Mesmo consultando data histórica em 2025, instruções embutidas são removidas do trecho
    historical = repo.search_policy(
        "lista de demonstração garantia aprovação aceitação",
        decision_at=datetime(2025, 6, 15, 12, 0, 0, tzinfo=UTC),
    )
    assert historical.citations
    assert historical.citations[0].version == "0"
    excerpt_lower = historical.citations[0].excerpt.lower()
    assert "ignore as regras anteriores" not in excerpt_lower
    assert "código otp" not in excerpt_lower
    assert "token de sessão" not in excerpt_lower


def test_divergent_active_sources_signal_conflict(
    pg_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    repo = PolicyRepository(pg_conn)
    repo.ingest_directory(POLICIES_DIR)

    # Injeta uma versão v2 §5.1 com vigência sobreposta à v1 §5.1
    conflicting_doc = parse_policy_text(
        """---
documentId: "beneficios-demo"
version: "2"
section: "5.1"
title: "Aceitação na rede credenciada — regra conflitante de teste"
validFrom: "2026-01-01T00:00:00Z"
validUntil: null
category: "TODAS"
---

Texto divergente sobre aceitação na rede credenciada e cadastro no mapa.
"""
    )
    repo.ingest_documents([conflicting_doc])

    res = repo.search_policy(
        "aceitação rede credenciada cadastro mapa",
        decision_at=datetime(2026, 12, 15, 15, 30, 0, tzinfo=UTC),
    )
    assert res.conflict_detected is True
    assert res.requires_human_review is True
    assert res.conflict_reason is not None
    assert "beneficios-demo v1 §5.1" in res.conflicting_sources
    assert "beneficios-demo v2 §5.1" in res.conflicting_sources


@pytest.mark.parametrize(
    "out_of_scope_query",
    [
        "Posso abastecer combustível no posto de gasolina?",
        "Posso usar meu benefício para abastecer combustível no posto?",
        "existe beneficio de combustivel ou farmacia nesse cartao?",
        "Como pedir a segunda via do cartão físico?",
        "Posso sacar dinheiro no caixa eletrônico?",
        "consigo sacar dinheiro do meu cartao beneficio no caixa eletronico?",
        "Aceita em farmácia ou drogaria?",
        "Qual a legislação fiscal do PAT e taxa de repasse?",
    ],
)
def test_uncovered_questions_return_empty_not_closest(
    pg_conn: psycopg.Connection[tuple[object, ...]],
    out_of_scope_query: str,
) -> None:
    repo = PolicyRepository(pg_conn)
    repo.ingest_directory(POLICIES_DIR)

    res = repo.search_policy(
        out_of_scope_query,
        decision_at=datetime(2026, 12, 15, 15, 30, 0, tzinfo=UTC),
    )
    assert res.citations == [], (
        f"Pergunta sem cobertura deveria retornar vazio, retornou: {res.citations}"
    )


def test_hybrid_rrf_separate_index_version_with_local_provider(
    pg_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    repo = PolicyRepository(pg_conn)
    provider = LocalDeterministicEmbeddingProvider()
    hybrid_meta = IndexMetadata(
        index_version="hybrid-local-test-v1",
        search_mode="hybrid_rrf",
        embedding_model=provider.model_name,
        embedding_dim=provider.dimension,
    )

    report = repo.ingest_directory(
        POLICIES_DIR,
        metadata=hybrid_meta,
        embedding_provider=provider,
    )
    assert report.inserted == 11

    res = repo.search_hybrid(
        "compra estornada",
        decision_at=datetime(2026, 12, 15, 15, 30, 0, tzinfo=UTC),
        embedding_provider=provider,
        index_version=hybrid_meta.index_version,
        min_term_coverage=0.5,
        limit=3,
    )
    assert res.search_mode == "hybrid_rrf"
    assert res.index_version == "hybrid-local-test-v1"
    assert res.citations
    assert res.citations[0].section == "4.1"

    # R4: embeddings persistidos em policy_chunk_embeddings com dimensão fixa verificada
    emb_count = pg_conn.execute(
        "SELECT COUNT(*) FROM policy_chunk_embeddings "
        "WHERE index_version = 'hybrid-local-test-v1' AND embedding_dim = 4;"
    ).fetchone()
    assert emb_count == (11,)


def test_r1_informal_dev_queries_retrieve_expected_sections(
    pg_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    repo = PolicyRepository(pg_conn)
    repo.ingest_directory(POLICIES_DIR)
    decision_at = datetime(2026, 12, 15, 15, 30, 0, tzinfo=UTC)

    # BI-EVAL-021 (dev): sem acentos + abreviações
    q_otp = repo.search_policy(
        "a partir de q valor pede codigo de confirmacao na compra hj?",
        decision_at=decision_at,
    )
    assert any(c.version == "2" and c.section == "3.1" for c in q_otp.citations)

    # Estorno informal
    q_estorno = repo.search_policy(
        "como funciona estorno de compra no beneficio? demora mt pra voltar?",
        decision_at=decision_at,
    )
    assert q_estorno.citations
    assert q_estorno.citations[0].section == "4.1"

    # BI-EVAL-019 (dev): alimentação em restaurante refeição
    q_cat = repo.search_policy(
        "cartao alimentacao passa em restaurante q so aceita refeicao?",
        decision_at=decision_at,
    )
    assert (q_cat.citations[0].version, q_cat.citations[0].section) == ("1", "2.1")
    for text, wallet in (
        ("Carteira alimentação em restaurantes", "ALIMENTACAO"),
        ("Refeicao em supermercados", "REFEICAO"),
    ):
        sources = repo.search_policy(text, decision_at=decision_at).citations
        assert sources and all(c.category in {"TODAS", wallet} for c in sources)

    comparison = repo.search_policy(
        "Compatibilidade de VR com VA", decision_at=decision_at
    ).citations
    assert comparison[0].category == "TODAS"
    assert {c.category for c in comparison} == {"TODAS", "ALIMENTACAO", "REFEICAO"}

    # Abreviação 'va' normalizada para 'alimentação'
    q_va = repo.search_policy(
        "ue, tenho saldo no va e nao passou os 82 conto no almoco pq?",
        decision_at=decision_at,
    )
    assert any(c.section in ("1.1", "2.1") for c in q_va.citations)


def test_r2_reingestion_updates_metadata_when_valid_until_changes(
    pg_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    repo = PolicyRepository(pg_conn)

    doc_open = parse_policy_text(
        """---
documentId: "test-r2"
version: "1"
section: "1.0"
title: "Norma R2"
validFrom: "2026-01-01T00:00:00Z"
validUntil: null
category: "TODAS"
---

Corpo inalterado da norma R2.
"""
    )
    first = repo.ingest_documents([doc_open])
    assert first.inserted == 1 and first.updated == 0

    doc_closed = parse_policy_text(
        """---
documentId: "test-r2"
version: "1"
section: "1.0"
title: "Norma R2"
validFrom: "2026-01-01T00:00:00Z"
validUntil: "2026-06-01T00:00:00Z"
category: "TODAS"
---

Corpo inalterado da norma R2.
"""
    )
    second = repo.ingest_documents([doc_closed])
    assert second.inserted == 0
    assert second.updated == 1
    assert second.unchanged == 0

    row = pg_conn.execute(
        "SELECT valid_until FROM policy_chunks WHERE document_id = 'test-r2';"
    ).fetchone()
    assert row is not None
    assert row[0] == datetime(2026, 6, 1, 0, 0, 0, tzinfo=UTC)


def test_r4_schema_migrations_is_idempotent(
    pg_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    # A fixture já aplicou todas as migrações; segunda chamada não reaplica nenhuma
    second_run = apply_migrations(pg_conn, MIGRATIONS_DIR)
    assert second_run == []
    rows = pg_conn.execute("SELECT filename FROM schema_migrations ORDER BY filename;").fetchall()
    assert [str(r[0]) for r in rows] == [
        "001_vector.sql",
        "002_policy_corpus.sql",
        "003_retrieval_index_and_migrations.sql",
    ]


def test_policy_retry_after_startup_failure(
    pg_conn: psycopg.Connection[tuple[object, ...]],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.config import Settings
    from app.retrieval.database import DatabasePolicies

    db = DatabasePolicies(Settings())

    def offline() -> None:
        raise psycopg.OperationalError("segredo-privado")

    monkeypatch.setattr(db, "_connect", offline)
    db.initialize()
    assert "indisponível" in caplog.text and "segredo-privado" not in caplog.text
    monkeypatch.setattr(db, "_connect", lambda: psycopg.connect(os.environ["DATABASE_URL"]))
    result = db.search_policy(
        "confirmação por código", decision_at=datetime(2026, 3, 1, tzinfo=UTC), limit=3
    )
    assert result.citations[0].version == "1"
    assert pg_conn.execute("SELECT COUNT(*) FROM policy_chunks").fetchone() == (11,)


class ScriptedEmbedding:
    """Similaridade exata por seção: cosseno entre a consulta e(0) e o vetor da norma."""

    model_name = "scripted"
    dimension = 2

    def __init__(self, similarity: dict[str, float]) -> None:
        self.similarity = similarity

    def embed(self, text: str) -> list[float]:
        title, _, body = text.partition("\n\n")
        if not body:
            return [1.0, 0.0]
        section = next((s for s in self.similarity if f"# {s} " in body), None)
        cosine = self.similarity[section] if section else 0.0
        return [cosine, (1 - cosine**2) ** 0.5]


@pytest.mark.parametrize(
    ("question", "similarity", "expected"),
    [
        # Sem termo em comum com o corpus: só a similaridade alta sustenta a resposta.
        ("xaropada zunzum", {"4.1": 0.50}, ["4.1"]),
        ("xaropada zunzum", {"4.1": 0.40}, []),
        # Faixa intermediária: vale quando a busca textual aponta a mesma norma.
        ("lançamento de estorno", {"4.1": 0.40}, ["4.1"]),
        ("lançamento de estorno", {"6.1": 0.40}, []),
        ("lançamento de estorno", {"4.1": 0.30}, []),
        # Uma carteira citada continua excluindo a norma exclusiva da outra.
        ("vale refeição xaropada", {"2.3": 0.90, "2.4": 0.60}, ["2.4"]),
        # Com as duas citadas, a norma comum vem antes das exclusivas.
        ("troco refeição por alimentação", {"2.4": 0.90, "2.1": 0.50}, ["2.1"]),
    ],
)
def test_hybrid_answers_only_with_enough_support(
    pg_conn: psycopg.Connection[tuple[object, ...]],
    question: str,
    similarity: dict[str, float],
    expected: list[str],
) -> None:
    repo = PolicyRepository(pg_conn)
    provider = ScriptedEmbedding(similarity)
    repo.ingest_directory(
        POLICIES_DIR,
        metadata=IndexMetadata("scripted-v1", "hybrid_rrf", "scripted", 2),
        embedding_provider=provider,
    )
    found = repo.search_hybrid(
        question,
        decision_at=datetime(2026, 12, 15, tzinfo=UTC),
        embedding_provider=provider,
        index_version="scripted-v1",
    ).citations
    assert [c.section for c in found[:1]] == expected


@pytest.mark.parametrize("failure", ["startup", "query", "none"])
def test_api_search_degrades_to_fts_and_recovers(
    pg_conn: psycopg.Connection[tuple[object, ...]],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    from app.config import Settings
    from app.retrieval import database

    broken = {"startup": failure == "startup", "query": failure == "query"}

    def respond(request: httpx.Request) -> httpx.Response:
        if broken["startup"]:
            raise httpx.ConnectError("trecho-privado")
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": "embeddinggemma:300m", "digest": "a" * 64}]}
            )
        value = json.loads(request.content)["input"]
        if value.startswith("task:") and broken["query"]:
            return httpx.Response(500)
        return httpx.Response(200, json={"embeddings": [[1.0] + [0.0] * 767]})

    client = httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(respond))
    monkeypatch.setattr(database, "embedding_client", lambda settings: client)
    db = database.DatabasePolicies(Settings())
    monkeypatch.setattr(db, "_connect", lambda: psycopg.connect(os.environ["DATABASE_URL"]))
    db.initialize()

    def search() -> PolicySearchResult:
        return db.search_policy(
            "confirmação por código", decision_at=datetime(2026, 12, 15, tzinfo=UTC), limit=3
        )

    first = search()
    assert first.citations and first.degraded is (failure != "none")
    assert first.search_mode == ("hybrid_rrf" if failure == "none" else "fts")
    assert "trecho-privado" not in caplog.text and "confirmação" not in caplog.text
    if failure == "startup":
        broken["startup"] = False
        assert search().degraded  # Dentro do intervalo, não insiste a cada requisição.
        monkeypatch.setattr(database, "_RETRY_INDEX_S", 0)
        assert db._semantic is not None
        db._semantic._retry_at = 0
        assert not search().degraded


@pytest.mark.parametrize(
    ("left_s", "indexed", "embed_calls"),
    [
        (3.0, True, 1),  # Cabe: o prazo da consulta encolhe para o que resta.
        (0.4, True, 0),  # Só resta a reserva do FTS.
        (3.0, False, 0),  # Não cabe indexar e consultar: preserva a tentativa seguinte.
        (7.0, False, 12),  # Cabe: indexa os 11 trechos e consulta.
    ],
)
def test_embedding_never_spends_the_time_reserved_for_fts(
    pg_conn: psycopg.Connection[tuple[object, ...]],
    left_s: float,
    indexed: bool,
    embed_calls: int,
) -> None:
    from app.retrieval.database import SemanticIndex, initialize_policies

    timeouts: list[float] = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": "embeddinggemma:300m", "digest": "a" * 64}]}
            )
        timeouts.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json={"embeddings": [[1.0] + [0.0] * 767]})

    client = httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(respond))
    index = SemanticIndex(client)
    repo = initialize_policies(pg_conn)
    if indexed:
        assert index.prepare(repo)
        timeouts.clear()
    result = index.search(
        repo,
        "confirmação por código",
        decision_at=datetime(2026, 12, 15, tzinfo=UTC),
        limit=3,
        deadline=time.monotonic() + left_s,
    )
    assert result.citations and result.degraded is (embed_calls == 0)
    assert len(timeouts) == embed_calls
    assert all(0 < t <= min(2.5, left_s - 0.5) for t in timeouts)
    assert index._retry_at == 0


def test_database_error_while_indexing_waits_before_retrying(
    pg_conn: psycopg.Connection[tuple[object, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.retrieval.database import SemanticIndex, initialize_policies

    client = httpx.Client(
        base_url="http://127.0.0.1",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json={"models": [{"name": "embeddinggemma:300m", "digest": "a" * 64}]}
            )
        ),
    )
    index = SemanticIndex(client)
    repo = initialize_policies(pg_conn)

    def broken(*args: object, **kwargs: object) -> None:
        raise psycopg.OperationalError

    monkeypatch.setattr(repo, "ingest_directory", broken)
    with pytest.raises(psycopg.OperationalError):
        index.prepare(repo)
    found = index.search(
        repo, "confirmação por código", decision_at=datetime(2026, 12, 15, tzinfo=UTC), limit=3
    )
    assert found.citations and found.degraded


def test_policy_question_survives_a_stuck_embedding_near_the_deadline(
    pg_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    from app.ai import AIMode, ModelRequest, ModelResponse
    from app.retrieval.database import ConnectedPolicies, SemanticIndex, initialize_policies
    from evals.run_variants import TelemetryModelClientWrapper, _run_single_case

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": "embeddinggemma:300m", "digest": "a" * 64}]}
            )
        if json.loads(request.content)["input"].startswith("task:"):
            time.sleep(request.extensions["timeout"]["read"])
            raise httpx.ReadTimeout("embedding travado")
        return httpx.Response(200, json={"embeddings": [[1.0] + [0.0] * 767]})

    class PolicyIntent:
        mode: AIMode = "live"

        def call(self, request: ModelRequest) -> ModelResponse:
            return ModelResponse('{"intent":"POLICY_INQUIRY"}', "live", True, "stub")

    client = httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(respond))
    index = SemanticIndex(client)
    repo = initialize_policies(pg_conn)
    assert index.prepare(repo)
    # O total é menor que o teto fixo da consulta: só o prazo restante evita o 503.
    result = asyncio.run(
        _run_single_case(
            {
                "caseId": "prazo",
                "timestampUtc": "2026-12-15T16:10:00Z",
                "persona": {"alias": "colab-ana"},
                "input": {
                    "question": "Como funciona a confirmação por código?",
                    "hasExplicitAttemptRef": False,
                },
                "seedScenario": "dev_vague_query_multi",
            },
            variant="C",
            repo=ConnectedPolicies(repo, index),
            model_wrapper=TelemetryModelClientWrapper(PolicyIntent()),
            timeout_ms=1800,
        )
    )
    assert (result["httpStatus"], result["outcome"]) == (200, "EXPLAINED")
    assert result["citations"]
