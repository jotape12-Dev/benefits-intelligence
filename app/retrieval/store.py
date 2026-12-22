from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import psycopg

from app.retrieval.fts import (
    adaptive_min_term_coverage,
    build_portuguese_tsquery,
    extract_search_terms,
)
from app.retrieval.models import (
    DEFAULT_INDEX_VERSION,
    IndexMetadata,
    IngestionReport,
    PolicyCategory,
    PolicyCitation,
    PolicyDocument,
    PolicySearchResult,
    SearchMode,
)
from app.retrieval.parser import build_safe_excerpt, load_policy_corpus
from app.retrieval.ranking import (
    DisabledEmbeddingProvider,
    EmbeddingProvider,
    detect_source_conflicts,
    reciprocal_rank_fusion,
)

# SQL com filtros de vigência [valid_from, valid_until) e categoria aplicados ANTES do ranqueamento.
# Exige cobertura mínima de termos significativos (min_term_coverage) para que perguntas
# sem cobertura retornem vazio em vez do documento "mais parecido" por um único termo periférico.
_FTS_SEARCH_SQL = """
WITH eligible AS (
    SELECT
        chunk_id,
        document_id,
        version,
        section,
        title,
        valid_from,
        valid_until,
        category,
        content,
        content_hash,
        has_untrusted_instruction,
        search_vector_pt
    FROM policy_chunks
    WHERE index_version = %(index_version)s
      AND valid_from <= %(decision_at)s
      AND (valid_until IS NULL OR %(decision_at)s < valid_until)
      AND (%(category)s::text IS NULL OR category = 'TODAS' OR category = %(category)s)
),
query_cte AS (
    SELECT to_tsquery('pt_unaccent', %(tsquery)s) AS q
),
query_lexemes AS (
    SELECT DISTINCT lexeme
    FROM unnest(tsvector_to_array(to_tsvector('pt_unaccent', %(terms_text)s))) AS lexeme
),
lexeme_total AS (
    SELECT GREATEST(COUNT(*), 1)::double precision AS total FROM query_lexemes
),
scored AS (
    SELECT
        e.chunk_id,
        e.document_id,
        e.version,
        e.section,
        e.title,
        e.valid_from,
        e.valid_until,
        e.category,
        e.content,
        e.content_hash,
        e.has_untrusted_instruction,
        ts_rank_cd(e.search_vector_pt, query_cte.q, 32)::double precision AS rank_score,
        (
            SELECT COUNT(*)::double precision
            FROM query_lexemes ql
            WHERE e.search_vector_pt @@ to_tsquery('simple', ql.lexeme)
        ) / lt.total AS term_coverage
    FROM eligible e, query_cte, lexeme_total lt
    WHERE e.search_vector_pt @@ query_cte.q
)
SELECT
    chunk_id,
    document_id,
    version,
    section,
    title,
    valid_from,
    valid_until,
    category,
    content,
    content_hash,
    has_untrusted_instruction,
    rank_score
FROM scored
WHERE rank_score >= %(min_rank)s
  AND term_coverage >= %(min_term_coverage)s
ORDER BY
    rank_score DESC,
    term_coverage DESC,
    document_id ASC,
    section ASC,
    version DESC
LIMIT %(candidate_limit)s;
"""

_SEMANTIC_SEARCH_SQL = """
WITH eligible AS (
    SELECT
        c.chunk_id,
        c.document_id,
        c.version,
        c.section,
        c.title,
        c.valid_from,
        c.valid_until,
        c.category,
        c.content,
        c.content_hash,
        c.has_untrusted_instruction,
        e.embedding
    FROM policy_chunks c
    JOIN policy_chunk_embeddings e
      ON e.chunk_id = c.chunk_id
     AND e.index_version = c.index_version
    WHERE c.index_version = %(index_version)s
      AND e.embedding_dim = %(embedding_dim)s
      AND c.valid_from <= %(decision_at)s
      AND (c.valid_until IS NULL OR %(decision_at)s < c.valid_until)
      AND (%(category)s::text IS NULL OR c.category = 'TODAS' OR c.category = %(category)s)
)
SELECT
    chunk_id,
    document_id,
    version,
    section,
    title,
    valid_from,
    valid_until,
    category,
    content,
    content_hash,
    has_untrusted_instruction,
    (1.0 - (embedding <=> %(query_embedding)s::vector))::double precision AS sim_score
FROM eligible
WHERE (1.0 - (embedding <=> %(query_embedding)s::vector)) >= %(min_similarity)s
ORDER BY embedding <=> %(query_embedding)s::vector ASC, document_id ASC, section ASC
LIMIT %(candidate_limit)s;
"""


def _ensure_utc(instant: datetime) -> datetime:
    if instant.tzinfo is None:
        raise ValueError("decision_at deve incluir fuso horário (ex.: timezone.utc)")
    return instant.astimezone(UTC)


def _scope_from_terms(terms: Sequence[str]) -> tuple[PolicyCategory | None, bool]:
    """Uma carteira citada restringe às normas dela e às comuns. Duas pedem comparação."""
    wallets = {"alimentação", "refeição"}.intersection(terms)
    if len(wallets) == 1:
        return ("ALIMENTACAO" if "alimentação" in wallets else "REFEICAO"), False
    return None, len(wallets) > 1


def _cover_wallet_scopes(
    ranked: list[tuple[PolicyDocument, float]],
) -> list[tuple[PolicyDocument, float]]:
    """Cobre os dois escopos sem usar uma norma exclusiva como regra comum."""
    selected = []
    for scope in ("TODAS", "ALIMENTACAO", "REFEICAO"):
        candidates = [pair for pair in ranked if pair[0].category == scope]
        if candidates:
            selected.append(candidates[0])
    selected.sort(key=lambda pair: (pair[0].category != "TODAS", -pair[1]))
    return selected + [pair for pair in ranked if pair not in selected]


def _format_vector(values: Sequence[float]) -> str:
    return "[" + ",".join(f"{v:.8f}" for v in values) + "]"


def apply_migrations(
    conn: psycopg.Connection[tuple[object, ...]], migrations_dir: Path
) -> list[str]:
    """Aplica migrações SQL em ordem lexicográfica com controle de versão (R4)."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            filename TEXT PRIMARY KEY,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
    )
    already_applied = {
        str(row[0]) for row in conn.execute("SELECT filename FROM schema_migrations;").fetchall()
    }
    applied: list[str] = []
    for sql_file in sorted(migrations_dir.glob("*.sql")):
        if sql_file.name in already_applied:
            continue
        sql = sql_file.read_text(encoding="utf-8")
        conn.execute(sql)
        conn.execute(
            "INSERT INTO schema_migrations (filename) VALUES (%(filename)s) "
            "ON CONFLICT (filename) DO NOTHING;",
            {"filename": sql_file.name},
        )
        applied.append(sql_file.name)
    conn.commit()
    return applied


class PolicyRepository:
    """Ingestão idempotente e recuperação documental com citações geradas pelo servidor."""

    def __init__(self, conn: psycopg.Connection[tuple[object, ...]]) -> None:
        self._conn = conn

    def ensure_index_metadata(self, metadata: IndexMetadata) -> None:
        self._conn.execute(
            """
            INSERT INTO policy_index_metadata (
                index_version, search_mode, embedding_model, embedding_dim, fts_config
            )
            VALUES (
                %(index_version)s, %(search_mode)s, %(embedding_model)s,
                %(embedding_dim)s, %(fts_config)s
            )
            ON CONFLICT (index_version) DO UPDATE SET
                search_mode = EXCLUDED.search_mode,
                embedding_model = EXCLUDED.embedding_model,
                embedding_dim = EXCLUDED.embedding_dim,
                fts_config = EXCLUDED.fts_config,
                updated_at = NOW();
            """,
            {
                "index_version": metadata.index_version,
                "search_mode": metadata.search_mode,
                "embedding_model": metadata.embedding_model,
                "embedding_dim": metadata.embedding_dim,
                "fts_config": metadata.fts_config,
            },
        )
        self._conn.commit()

    def get_index_metadata(
        self, index_version: str = DEFAULT_INDEX_VERSION
    ) -> IndexMetadata | None:
        row = self._conn.execute(
            """
            SELECT index_version, search_mode, embedding_model, embedding_dim, fts_config
            FROM policy_index_metadata
            WHERE index_version = %(index_version)s;
            """,
            {"index_version": index_version},
        ).fetchone()
        if row is None:
            return None
        return IndexMetadata(
            index_version=str(row[0]),
            search_mode=cast(SearchMode, str(row[1])),
            embedding_model=str(row[2]),
            embedding_dim=int(cast(int, row[3])),
            fts_config=str(row[4]),
        )

    def ingest_documents(
        self,
        documents: Sequence[PolicyDocument],
        *,
        metadata: IndexMetadata | None = None,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> IngestionReport:
        """Ingere documentos de forma idempotente preservando versões antigas."""
        meta = metadata or IndexMetadata()
        provider: EmbeddingProvider = embedding_provider or DisabledEmbeddingProvider()
        use_embeddings = meta.search_mode in ("semantic", "hybrid_rrf")

        if use_embeddings and provider.dimension != meta.embedding_dim:
            raise ValueError(
                f"Dimensão do provedor ({provider.dimension}) "
                f"difere do índice ({meta.embedding_dim})"
            )

        self.ensure_index_metadata(meta)

        inserted = 0
        updated = 0
        unchanged = 0

        for doc in documents:
            existing = self._conn.execute(
                """
                SELECT chunk_id, content_hash
                FROM policy_chunks
                WHERE document_id = %(document_id)s
                  AND version = %(version)s
                  AND section = %(section)s
                  AND index_version = %(index_version)s;
                """,
                {
                    "document_id": doc.document_id,
                    "version": doc.version,
                    "section": doc.section,
                    "index_version": meta.index_version,
                },
            ).fetchone()

            if existing is not None and str(existing[1]) == doc.content_hash:
                unchanged += 1
                continue

            vector_str: str | None = None
            if use_embeddings:
                vec = provider.embed(f"{doc.title}\n\n{doc.content}")
                if len(vec) != meta.embedding_dim:
                    raise ValueError(
                        f"Embedding retornado com dimensão {len(vec)} != {meta.embedding_dim}"
                    )
                vector_str = _format_vector(vec)

            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO policy_chunks (
                        chunk_id, document_id, version, section, title,
                        valid_from, valid_until, category, content, content_hash,
                        index_version, has_untrusted_instruction, embedding
                    )
                    VALUES (
                        %(chunk_id)s, %(document_id)s, %(version)s, %(section)s, %(title)s,
                        %(valid_from)s, %(valid_until)s, %(category)s, %(content)s,
                        %(content_hash)s, %(index_version)s, %(has_untrusted_instruction)s,
                        %(embedding)s::vector
                    );
                    """,
                    {
                        "chunk_id": doc.chunk_id,
                        "document_id": doc.document_id,
                        "version": doc.version,
                        "section": doc.section,
                        "title": doc.title,
                        "valid_from": doc.valid_from,
                        "valid_until": doc.valid_until,
                        "category": doc.category,
                        "content": doc.content,
                        "content_hash": doc.content_hash,
                        "index_version": meta.index_version,
                        "has_untrusted_instruction": doc.has_untrusted_instruction,
                        "embedding": vector_str,
                    },
                )
                inserted += 1
            else:
                self._conn.execute(
                    """
                    UPDATE policy_chunks
                    SET title = %(title)s,
                        valid_from = %(valid_from)s,
                        valid_until = %(valid_until)s,
                        category = %(category)s,
                        content = %(content)s,
                        content_hash = %(content_hash)s,
                        has_untrusted_instruction = %(has_untrusted_instruction)s,
                        embedding = %(embedding)s::vector,
                        ingested_at = NOW()
                    WHERE document_id = %(document_id)s
                      AND version = %(version)s
                      AND section = %(section)s
                      AND index_version = %(index_version)s;
                    """,
                    {
                        "document_id": doc.document_id,
                        "version": doc.version,
                        "section": doc.section,
                        "index_version": meta.index_version,
                        "title": doc.title,
                        "valid_from": doc.valid_from,
                        "valid_until": doc.valid_until,
                        "category": doc.category,
                        "content": doc.content,
                        "content_hash": doc.content_hash,
                        "has_untrusted_instruction": doc.has_untrusted_instruction,
                        "embedding": vector_str,
                    },
                )
                updated += 1

            if use_embeddings and vector_str is not None:
                chunk_id_db = str(existing[0]) if existing is not None else doc.chunk_id
                self._conn.execute(
                    """
                    INSERT INTO policy_chunk_embeddings (
                        chunk_id, index_version, embedding_dim, embedding
                    )
                    VALUES (
                        %(chunk_id)s, %(index_version)s, %(embedding_dim)s, %(embedding)s::vector
                    )
                    ON CONFLICT (chunk_id, index_version) DO UPDATE SET
                        embedding_dim = EXCLUDED.embedding_dim,
                        embedding = EXCLUDED.embedding,
                        updated_at = NOW();
                    """,
                    {
                        "chunk_id": chunk_id_db,
                        "index_version": meta.index_version,
                        "embedding_dim": meta.embedding_dim,
                        "embedding": vector_str,
                    },
                )

        self._conn.commit()
        return IngestionReport(
            index_version=meta.index_version,
            inserted=inserted,
            updated=updated,
            unchanged=unchanged,
        )

    def ingest_directory(
        self,
        directory: Path,
        *,
        metadata: IndexMetadata | None = None,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> IngestionReport:
        meta = metadata or IndexMetadata()
        docs = load_policy_corpus(directory, index_version=meta.index_version)
        return self.ingest_documents(docs, metadata=meta, embedding_provider=embedding_provider)

    def search_section(self, section: str, *, decision_at: datetime) -> PolicySearchResult:
        """D22. Recupera a regra da decisão sem depender das palavras da pergunta."""
        rows = self._conn.execute(
            """
            SELECT chunk_id, document_id, version, section, title, valid_from, valid_until,
                   category, content, content_hash, has_untrusted_instruction
            FROM policy_chunks
            WHERE index_version = %s AND document_id = 'beneficios-demo' AND section = %s
              AND valid_from <= %s AND (valid_until IS NULL OR %s < valid_until)
            ORDER BY version
            """,
            (DEFAULT_INDEX_VERSION, section, _ensure_utc(decision_at), decision_at),
        ).fetchall()
        return self._build_search_result(
            [(self._row_to_document(row), 1.0) for row in rows],
            limit=1,
            index_version=DEFAULT_INDEX_VERSION,
            search_mode="fts",
        )

    def search_policy(
        self,
        query: str,
        *,
        decision_at: datetime,
        category: PolicyCategory | None = None,
        limit: int = 3,
        index_version: str = DEFAULT_INDEX_VERSION,
        min_rank: float = 0.01,
        min_term_coverage: float | None = None,
    ) -> PolicySearchResult:
        """Baseline B: busca textual em português com filtros ANTES do ranqueamento."""
        if limit <= 0:
            raise ValueError("limit deve ser positivo")

        decision_utc = _ensure_utc(decision_at)
        terms = extract_search_terms(query)
        compare_wallets = False
        if category is None:
            category, compare_wallets = _scope_from_terms(terms)
        tsquery = build_portuguese_tsquery(query)
        if tsquery is None or not terms:
            return PolicySearchResult(
                citations=[],
                index_version=index_version,
                search_mode="fts",
            )

        effective_coverage = (
            min_term_coverage
            if min_term_coverage is not None
            else adaptive_min_term_coverage(len(terms))
        )

        # Buscamos até max(limit * 3, 10) elegíveis para detectar eventuais versões conflitantes
        # antes de truncar no top-N final.
        candidate_limit = max(limit * 3, 10)
        rows = self._conn.execute(
            _FTS_SEARCH_SQL,
            {
                "index_version": index_version,
                "decision_at": decision_utc,
                "category": category,
                "tsquery": tsquery,
                "terms_text": " ".join(terms),
                "min_rank": min_rank,
                "min_term_coverage": effective_coverage,
                "candidate_limit": candidate_limit,
            },
        ).fetchall()

        if not rows:
            return PolicySearchResult(
                citations=[],
                index_version=index_version,
                search_mode="fts",
            )

        docs_with_scores: list[tuple[PolicyDocument, float]] = [
            (self._row_to_document(row), float(cast(float, row[11]))) for row in rows
        ]
        if compare_wallets:
            docs_with_scores = _cover_wallet_scopes(docs_with_scores)
        return self._build_search_result(
            docs_with_scores,
            limit=limit,
            index_version=index_version,
            search_mode="fts",
        )

    def search_hybrid(
        self,
        query: str,
        *,
        decision_at: datetime,
        embedding_provider: EmbeddingProvider,
        category: PolicyCategory | None = None,
        limit: int = 3,
        index_version: str = DEFAULT_INDEX_VERSION,
        min_rank: float = 0.01,
        min_term_coverage: float | None = None,
        min_similarity: float = 0.44,
        corroborated_similarity: float = 0.36,
        rrf_k: int = 60,
    ) -> PolicySearchResult:
        """FTS e pgvector fundidos por RRF, com abstenção decidida antes da fusão.

        O vizinho mais próximo sempre existe, mesmo sem resposta no corpus. Por isso a melhor
        norma precisa de similaridade suficiente sozinha (`min_similarity`) ou, abaixo disso,
        de confirmação pela busca textual (`corroborated_similarity`). Limiares calibrados
        para EmbeddingGemma em docs/busca-hibrida.md. Trocar o modelo exige recalibrar.
        """
        if limit <= 0:
            raise ValueError("limit deve ser positivo")
        if embedding_provider.dimension <= 0:
            return self.search_policy(
                query,
                decision_at=decision_at,
                category=category,
                limit=limit,
                index_version=index_version,
                min_rank=min_rank,
                min_term_coverage=min_term_coverage,
            )

        decision_utc = _ensure_utc(decision_at)
        candidate_limit = max(limit * 3, 10)
        doc_by_id: dict[str, PolicyDocument] = {}

        fts_ids: list[str] = []
        terms = extract_search_terms(query)
        compare_wallets = False
        if category is None:
            category, compare_wallets = _scope_from_terms(terms)
        tsquery = build_portuguese_tsquery(query)
        if tsquery is not None and terms:
            effective_coverage = (
                min_term_coverage
                if min_term_coverage is not None
                else adaptive_min_term_coverage(len(terms))
            )
            fts_rows = self._conn.execute(
                _FTS_SEARCH_SQL,
                {
                    "index_version": index_version,
                    "decision_at": decision_utc,
                    "category": category,
                    "tsquery": tsquery,
                    "terms_text": " ".join(terms),
                    "min_rank": min_rank,
                    "min_term_coverage": effective_coverage,
                    "candidate_limit": candidate_limit,
                },
            ).fetchall()
            for row in fts_rows:
                doc = self._row_to_document(row)
                doc_by_id[doc.chunk_id] = doc
                fts_ids.append(doc.chunk_id)

        query_vec = embedding_provider.embed(query)
        sem_rows = self._conn.execute(
            _SEMANTIC_SEARCH_SQL,
            {
                "index_version": index_version,
                "embedding_dim": embedding_provider.dimension,
                "decision_at": decision_utc,
                "category": category,
                "query_embedding": _format_vector(query_vec),
                "min_similarity": min(corroborated_similarity, min_similarity),
                "candidate_limit": candidate_limit,
            },
        ).fetchall()
        sem_ids: list[str] = []
        best_similarity = float(cast(float, sem_rows[0][11])) if sem_rows else 0.0
        for row in sem_rows:
            doc = self._row_to_document(row)
            doc_by_id[doc.chunk_id] = doc
            sem_ids.append(doc.chunk_id)

        supported = best_similarity >= min_similarity or (
            bool(sem_ids) and sem_ids[0] in fts_ids[:limit]
        )
        if not supported:
            return PolicySearchResult(
                citations=[],
                index_version=index_version,
                search_mode="hybrid_rrf",
            )

        fused = reciprocal_rank_fusion(fts_ids, sem_ids, k=rrf_k)
        # Empate é comum (1ª de uma lista contra 1ª da outra). Decide a similaridade, não o ID.
        semantic_rank = {cid: rank for rank, cid in enumerate(sem_ids)}
        fused.sort(key=lambda item: (-item[1], semantic_rank.get(item[0], len(sem_ids))))
        docs_with_scores = [(doc_by_id[cid], score) for cid, score in fused]
        if compare_wallets:
            docs_with_scores = _cover_wallet_scopes(docs_with_scores)
        return self._build_search_result(
            docs_with_scores,
            limit=limit,
            index_version=index_version,
            search_mode="hybrid_rrf",
        )

    def _build_search_result(
        self,
        docs_with_scores: Sequence[tuple[PolicyDocument, float]],
        *,
        limit: int,
        index_version: str,
        search_mode: SearchMode,
    ) -> PolicySearchResult:
        all_docs = [doc for doc, _ in docs_with_scores]
        conflict_detected, conflict_reason, conflicting_sources = detect_source_conflicts(all_docs)

        citations: list[PolicyCitation] = []
        for idx, (doc, score) in enumerate(docs_with_scores[:limit], start=1):
            citations.append(
                PolicyCitation(
                    id=f"reg-{idx}",
                    document=doc.document_id,
                    version=doc.version,
                    section=doc.section,
                    title=doc.title,
                    excerpt=build_safe_excerpt(doc.content),
                    chunk_id=doc.chunk_id,
                    valid_from=doc.valid_from,
                    valid_until=doc.valid_until,
                    category=doc.category,
                    score=score,
                )
            )

        return PolicySearchResult(
            citations=citations,
            conflict_detected=conflict_detected,
            conflict_reason=conflict_reason,
            conflicting_sources=conflicting_sources,
            requires_human_review=conflict_detected,
            index_version=index_version,
            search_mode=search_mode,
        )

    @staticmethod
    def _row_to_document(row: tuple[object, ...]) -> PolicyDocument:
        valid_from = cast(datetime, row[5]).astimezone(UTC)
        valid_until_raw = cast(datetime | None, row[6])
        valid_until = valid_until_raw.astimezone(UTC) if valid_until_raw is not None else None
        return PolicyDocument(
            chunk_id=str(row[0]),
            document_id=str(row[1]),
            version=str(row[2]),
            section=str(row[3]),
            title=str(row[4]),
            valid_from=valid_from,
            valid_until=valid_until,
            category=cast(PolicyCategory, str(row[7])),
            content=str(row[8]),
            content_hash=str(row[9]),
            has_untrusted_instruction=bool(row[10]),
        )
