-- Generated from AGN-DOC-09 for SVC-05 (knowledge-service). Do not edit by hand.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE index_version_status AS ENUM ('BUILDING', 'ACTIVE', 'RETIRED');
CREATE TYPE language AS ENUM ('EN', 'HI', 'KN', 'TE', 'TA');
CREATE TYPE knowledge_document AS ENUM ('UPLOADED', 'INDEXING', 'INDEXED', 'FAILED', 'RETIRED');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE index_versions (
  id uuid NOT NULL,
  embedding_model varchar(80) NOT NULL,
  embedding_dim smallint NOT NULL,
  reranker_model varchar(80) NOT NULL,
  status index_version_status NOT NULL DEFAULT 'BUILDING',
  activated_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_index_versions PRIMARY KEY (id)
);
CREATE TRIGGER trg_index_versions_updated BEFORE UPDATE ON index_versions FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE documents (
  id uuid NOT NULL,
  title text NOT NULL,
  publisher text NOT NULL,
  source_url text,
  language language NOT NULL,
  crop_codes varchar(30)[] NOT NULL DEFAULT '{}',
  disease_codes varchar(60)[] NOT NULL DEFAULT '{}',
  publication_date date NOT NULL,
  licence text NOT NULL,
  media_id uuid NOT NULL,
  status knowledge_document NOT NULL DEFAULT 'UPLOADED',
  needs_review boolean NOT NULL DEFAULT false,
  error text,
  retired_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_documents PRIMARY KEY (id)
);
CREATE INDEX ix_documents_status ON documents USING btree (status);
CREATE INDEX ix_documents_crops ON documents USING gin (crop_codes);
CREATE INDEX ix_documents_diseases ON documents USING gin (disease_codes);
CREATE TRIGGER trg_documents_updated BEFORE UPDATE ON documents FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE chunks (
  id uuid NOT NULL,
  document_id uuid NOT NULL,
  index_version_id uuid NOT NULL,
  seq int NOT NULL,
  section text,
  language language NOT NULL,
  text text NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
  embedding vector(1024) NOT NULL,
  token_count int NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_chunks PRIMARY KEY (id),
  CONSTRAINT fk_chunks_document_id FOREIGN KEY (document_id) REFERENCES documents (id) ON DELETE CASCADE,
  CONSTRAINT fk_chunks_index_version_id FOREIGN KEY (index_version_id) REFERENCES index_versions (id) ON DELETE CASCADE
);
CREATE INDEX ix_chunks_doc ON chunks USING btree (document_id);
CREATE INDEX ix_chunks_version ON chunks USING btree (index_version_id);
CREATE INDEX ix_chunks_tsv ON chunks USING gin (tsv);
CREATE INDEX ix_chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE TABLE outbox_events (
  id uuid NOT NULL,
  seq bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  event_type varchar(80) NOT NULL,
  partition_key varchar(80) NOT NULL,
  payload jsonb NOT NULL,
  status outbox_record NOT NULL DEFAULT 'PENDING',
  created_at timestamptz NOT NULL DEFAULT now(),
  published_at timestamptz,
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_outbox_events PRIMARY KEY (id)
);
CREATE INDEX ix_outbox_events_pending ON outbox_events USING btree (seq) WHERE status = 'PENDING';
CREATE TRIGGER trg_outbox_events_updated BEFORE UPDATE ON outbox_events FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE processed_events (
  event_id uuid NOT NULL,
  event_type varchar(80) NOT NULL,
  status consumed_event NOT NULL DEFAULT 'RECEIVED',
  attempts smallint NOT NULL DEFAULT 0,
  last_error text,
  processed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_processed_events PRIMARY KEY (event_id)
);
CREATE INDEX ix_processed_events_age ON processed_events USING btree (processed_at);
