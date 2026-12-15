-- R1/R4: configuração FTS português sem acentos (pt_unaccent), controle de versão de migrações
-- e tabela dedicada de embeddings com dimensão fixa por índice.

CREATE EXTENSION IF NOT EXISTS unaccent;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_ts_config WHERE cfgname = 'pt_unaccent'
    ) THEN
        CREATE TEXT SEARCH CONFIGURATION pt_unaccent (COPY = portuguese);
        ALTER TEXT SEARCH CONFIGURATION pt_unaccent
            ALTER MAPPING FOR hword, hword_part, word
            WITH unaccent, portuguese_stem;
    END IF;
END
$$;

ALTER TABLE policy_chunks
    ADD COLUMN IF NOT EXISTS search_vector_pt TSVECTOR GENERATED ALWAYS AS (
        setweight(to_tsvector('pt_unaccent', coalesce(title, '')), 'A') ||
        setweight(to_tsvector('pt_unaccent', coalesce(content, '')), 'B')
    ) STORED;

CREATE INDEX IF NOT EXISTS idx_policy_chunks_fts_pt
    ON policy_chunks USING GIN (search_vector_pt);

CREATE TABLE IF NOT EXISTS schema_migrations (
    filename TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS policy_chunk_embeddings (
    chunk_id TEXT NOT NULL REFERENCES policy_chunks(chunk_id) ON DELETE CASCADE,
    index_version TEXT NOT NULL REFERENCES policy_index_metadata(index_version) ON DELETE CASCADE,
    embedding_dim INTEGER NOT NULL CHECK (embedding_dim > 0),
    embedding VECTOR NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (chunk_id, index_version),
    CONSTRAINT chk_embedding_fixed_dim CHECK (vector_dims(embedding) = embedding_dim)
);

CREATE INDEX IF NOT EXISTS idx_policy_chunk_embeddings_index
    ON policy_chunk_embeddings (index_version);
