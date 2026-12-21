-- Generated from AGN-DOC-09 for SVC-04 (assistant-service). Do not edit by hand.
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE language AS ENUM ('EN', 'HI', 'KN', 'TE', 'TA');
CREATE TYPE input_mode AS ENUM ('TEXT', 'VOICE');
CREATE TYPE turn_outcome AS ENUM ('ANSWERED', 'FALLBACK_LOW_RELEVANCE', 'FALLBACK_SAFETY', 'FALLBACK_LLM_UNAVAILABLE', 'FAILED');
CREATE TYPE correction_status AS ENUM ('PENDING', 'APPROVED', 'REJECTED');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE sessions (
  id uuid NOT NULL,
  user_id uuid NOT NULL,
  language language NOT NULL,
  title varchar(120),
  last_active_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_sessions PRIMARY KEY (id)
);
CREATE INDEX ix_sessions_user_recent ON sessions USING btree (user_id, last_active_at DESC);
CREATE INDEX ix_sessions_age ON sessions USING btree (last_active_at);
CREATE TRIGGER trg_sessions_updated BEFORE UPDATE ON sessions FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE turns (
  id uuid NOT NULL,
  session_id uuid NOT NULL,
  seq int NOT NULL,
  input_mode input_mode NOT NULL,
  question_text text NOT NULL,
  question_language language NOT NULL,
  audio_media_id uuid,
  transcript_confidence real,
  answer_text text,
  outcome turn_outcome NOT NULL,
  model_version varchar(60),
  index_version_id uuid,
  latency_ms int,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_turns PRIMARY KEY (id),
  CONSTRAINT fk_turns_session_id FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE CASCADE,
  CONSTRAINT uq_turns_1 UNIQUE (session_id, seq)
);
CREATE TABLE citations (
  turn_id uuid NOT NULL,
  idx smallint NOT NULL,
  document_id uuid NOT NULL,
  chunk_id uuid NOT NULL,
  title text NOT NULL,
  publisher text NOT NULL,
  section text,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_citations PRIMARY KEY (turn_id, idx),
  CONSTRAINT fk_citations_turn_id FOREIGN KEY (turn_id) REFERENCES turns (id) ON DELETE CASCADE
);
CREATE TABLE ratings (
  turn_id uuid NOT NULL,
  user_id uuid NOT NULL,
  helpful boolean NOT NULL DEFAULT false,
  reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_ratings PRIMARY KEY (turn_id),
  CONSTRAINT fk_ratings_turn_id FOREIGN KEY (turn_id) REFERENCES turns (id) ON DELETE CASCADE
);
CREATE INDEX ix_ratings_low ON ratings USING btree (created_at) WHERE helpful = false;
CREATE TRIGGER trg_ratings_updated BEFORE UPDATE ON ratings FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE tool_calls (
  id uuid NOT NULL,
  turn_id uuid NOT NULL,
  tool varchar(40) NOT NULL,
  arguments jsonb NOT NULL,
  result jsonb,
  status varchar(20) NOT NULL,
  latency_ms int,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_tool_calls PRIMARY KEY (id),
  CONSTRAINT fk_tool_calls_turn_id FOREIGN KEY (turn_id) REFERENCES turns (id) ON DELETE CASCADE
);
CREATE INDEX ix_tool_calls_turn ON tool_calls USING btree (turn_id);
CREATE TABLE expert_corrections (
  id uuid NOT NULL,
  turn_id uuid NOT NULL,
  expert_id uuid NOT NULL,
  note text NOT NULL,
  source_references text,
  status correction_status NOT NULL DEFAULT 'PENDING',
  document_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_expert_corrections PRIMARY KEY (id),
  CONSTRAINT fk_expert_corrections_turn_id FOREIGN KEY (turn_id) REFERENCES turns (id) ON DELETE CASCADE
);
CREATE INDEX ix_expert_corrections_status ON expert_corrections USING btree (status);
CREATE TRIGGER trg_expert_corrections_updated BEFORE UPDATE ON expert_corrections FOR EACH ROW EXECUTE FUNCTION set_updated_at();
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
