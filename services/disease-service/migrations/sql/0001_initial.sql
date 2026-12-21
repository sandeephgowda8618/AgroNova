-- Generated from AGN-DOC-09 for SVC-08 (disease-service). Do not edit by hand.
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE disease_model_version AS ENUM ('REGISTERED', 'CANDIDATE', 'ACTIVE', 'PREVIOUS', 'ARCHIVED', 'REFUSED');
CREATE TYPE diagnosis AS ENUM ('RECEIVED', 'QUEUED', 'PROCESSING', 'DIAGNOSED', 'UNSURE', 'HEALTHY', 'REJECTED', 'FAILED');
CREATE TYPE labeller_role AS ENUM ('FARMER', 'EXPERT');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE disease_classes (
  code varchar(60) NOT NULL,
  crop_code varchar(30) NOT NULL,
  names jsonb NOT NULL,
  is_healthy boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_disease_classes PRIMARY KEY (code)
);
CREATE TRIGGER trg_disease_classes_updated BEFORE UPDATE ON disease_classes FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE model_versions (
  id uuid NOT NULL,
  model_name varchar(40) NOT NULL,
  version varchar(20) NOT NULL,
  status disease_model_version NOT NULL DEFAULT 'REGISTERED',
  mlflow_run_id varchar(40) NOT NULL,
  metrics jsonb NOT NULL,
  thresholds jsonb NOT NULL,
  licence text NOT NULL,
  checksum varchar(64) NOT NULL,
  promoted_at timestamptz,
  promoted_by uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_model_versions PRIMARY KEY (id),
  CONSTRAINT uq_model_versions_1 UNIQUE (model_name, version)
);
CREATE UNIQUE INDEX uq_model_versions_2 ON model_versions (model_name) WHERE status = 'ACTIVE';
CREATE TRIGGER trg_model_versions_updated BEFORE UPDATE ON model_versions FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE diagnoses (
  id uuid NOT NULL,
  user_id uuid NOT NULL,
  media_id uuid NOT NULL,
  crop_hint varchar(30),
  status diagnosis NOT NULL DEFAULT 'RECEIVED',
  top_class_code varchar(60),
  top_probability real,
  model_version_id uuid,
  quality jsonb,
  rejection_reason varchar(30),
  processed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_diagnoses PRIMARY KEY (id),
  CONSTRAINT fk_diagnoses_top_class_code FOREIGN KEY (top_class_code) REFERENCES disease_classes (code),
  CONSTRAINT fk_diagnoses_model_version_id FOREIGN KEY (model_version_id) REFERENCES model_versions (id)
);
CREATE INDEX ix_diagnoses_user_recent ON diagnoses USING btree (user_id, created_at DESC);
CREATE INDEX ix_diagnoses_pending ON diagnoses USING btree (status, created_at) WHERE status IN ('QUEUED','PROCESSING');
CREATE TRIGGER trg_diagnoses_updated BEFORE UPDATE ON diagnoses FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE predictions (
  diagnosis_id uuid NOT NULL,
  rank smallint NOT NULL,
  class_code varchar(60) NOT NULL,
  probability real NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_predictions PRIMARY KEY (diagnosis_id, rank),
  CONSTRAINT fk_predictions_diagnosis_id FOREIGN KEY (diagnosis_id) REFERENCES diagnoses (id) ON DELETE CASCADE,
  CONSTRAINT fk_predictions_class_code FOREIGN KEY (class_code) REFERENCES disease_classes (code)
);
CREATE TABLE labels (
  id uuid NOT NULL,
  diagnosis_id uuid NOT NULL,
  labeller_id uuid NOT NULL,
  labeller_role labeller_role NOT NULL,
  class_code varchar(60) NOT NULL,
  note text,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_labels PRIMARY KEY (id),
  CONSTRAINT fk_labels_diagnosis_id FOREIGN KEY (diagnosis_id) REFERENCES diagnoses (id) ON DELETE CASCADE,
  CONSTRAINT fk_labels_class_code FOREIGN KEY (class_code) REFERENCES disease_classes (code)
);
CREATE INDEX ix_labels_diagnosis ON labels USING btree (diagnosis_id);
CREATE TABLE training_consents (
  user_id uuid NOT NULL,
  consented boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_training_consents PRIMARY KEY (user_id)
);
CREATE TRIGGER trg_training_consents_updated BEFORE UPDATE ON training_consents FOR EACH ROW EXECUTE FUNCTION set_updated_at();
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
