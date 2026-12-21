-- Generated from AGN-DOC-09 for SVC-15 (media-service). Do not edit by hand.
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE media_purpose AS ENUM ('DIAGNOSIS_IMAGE', 'COMMUNITY_IMAGE', 'MESSAGE_IMAGE', 'VOICE_NOTE', 'ASSISTANT_AUDIO', 'VERIFICATION_DOCUMENT', 'KNOWLEDGE_DOCUMENT', 'TTS_AUDIO', 'DEALER_PHOTO');
CREATE TYPE upload_status AS ENUM ('STARTED', 'COMPLETED', 'REJECTED', 'EXPIRED');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE upload_sessions (
  id uuid NOT NULL,
  owner_id uuid NOT NULL,
  purpose media_purpose NOT NULL,
  content_type varchar(60) NOT NULL,
  declared_size bigint NOT NULL,
  object_key varchar(200) NOT NULL,
  status upload_status NOT NULL DEFAULT 'STARTED',
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_upload_sessions PRIMARY KEY (id),
  CONSTRAINT uq_upload_sessions_object_key UNIQUE (object_key)
);
CREATE INDEX ix_upload_sessions_expiry ON upload_sessions USING btree (expires_at) WHERE status = 'STARTED';
CREATE TRIGGER trg_upload_sessions_updated BEFORE UPDATE ON upload_sessions FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE media_objects (
  id uuid NOT NULL,
  owner_id uuid NOT NULL,
  purpose media_purpose NOT NULL,
  upload_id uuid NOT NULL,
  bucket varchar(40) NOT NULL,
  object_key varchar(200) NOT NULL,
  content_type varchar(60) NOT NULL,
  size_bytes bigint NOT NULL,
  sha256 varchar(64) NOT NULL,
  width int,
  height int,
  duration_s real,
  deleted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_media_objects PRIMARY KEY (id),
  CONSTRAINT fk_media_objects_upload_id FOREIGN KEY (upload_id) REFERENCES upload_sessions (id),
  CONSTRAINT uq_media_objects_object_key UNIQUE (object_key)
);
CREATE INDEX ix_media_objects_owner ON media_objects USING btree (owner_id);
CREATE TRIGGER trg_media_objects_updated BEFORE UPDATE ON media_objects FOR EACH ROW EXECUTE FUNCTION set_updated_at();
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
