CREATE TABLE IF NOT EXISTS policy_index_metadata (
    index_version TEXT PRIMARY KEY,
    search_mode TEXT NOT NULL CHECK (search_mode IN ('fts', 'semantic', 'hybrid_rrf')),
    embedding_model TEXT NOT NULL,
    embedding_dim INTEGER NOT NULL CHECK (embedding_dim >= 0),
    fts_config TEXT NOT NULL DEFAULT 'portuguese',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS policy_chunks (
    chunk_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    version TEXT NOT NULL,
    section TEXT NOT NULL,
    title TEXT NOT NULL,
    valid_from TIMESTAMPTZ NOT NULL,
    valid_until TIMESTAMPTZ NULL,
    category TEXT NOT NULL CHECK (category IN ('TODAS', 'ALIMENTACAO', 'REFEICAO')),
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    index_version TEXT NOT NULL REFERENCES policy_index_metadata(index_version),
    has_untrusted_instruction BOOLEAN NOT NULL DEFAULT FALSE,
    search_vector TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('portuguese', coalesce(title, '')), 'A') ||
        setweight(to_tsvector('portuguese', coalesce(content, '')), 'B')
    ) STORED,
    embedding VECTOR NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_policy_doc_ver_sec_idx UNIQUE (document_id, version, section, index_version),
    CONSTRAINT chk_policy_validity_range CHECK (valid_until IS NULL OR valid_from < valid_until)
);

CREATE INDEX IF NOT EXISTS idx_policy_chunks_fts
    ON policy_chunks USING GIN (search_vector);

CREATE INDEX IF NOT EXISTS idx_policy_chunks_validity
    ON policy_chunks (index_version, category, valid_from, valid_until);

CREATE INDEX IF NOT EXISTS idx_policy_chunks_doc_section
    ON policy_chunks (index_version, document_id, section);
