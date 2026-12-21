-- Generated from AGN-DOC-09 for SVC-02 (identity-service). Do not edit by hand.
CREATE EXTENSION IF NOT EXISTS citext;
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE language AS ENUM ('EN', 'HI', 'KN', 'TE', 'TA');
CREATE TYPE account AS ENUM ('ACTIVE', 'LOCKED', 'SUSPENDED', 'DELETED');
CREATE TYPE user_role AS ENUM ('FARMER', 'EXPERT', 'DEALER', 'MODERATOR', 'ADMIN');
CREATE TYPE verification_role AS ENUM ('EXPERT', 'DEALER');
CREATE TYPE verification_application AS ENUM ('PENDING', 'APPROVED', 'REJECTED', 'EXPIRED');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE users (
  id uuid NOT NULL,
  mobile_e164 varchar(16),
  email citext,
  display_name varchar(80) NOT NULL,
  preferred_language language NOT NULL DEFAULT 'EN',
  status account NOT NULL DEFAULT 'ACTIVE',
  failed_login_count smallint NOT NULL DEFAULT 0,
  locked_until timestamptz,
  deleted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_users PRIMARY KEY (id),
  CONSTRAINT uq_users_mobile_e164 UNIQUE (mobile_e164),
  CONSTRAINT uq_users_email UNIQUE (email),
  CONSTRAINT ck_users_1 CHECK (mobile_e164 IS NOT NULL OR email IS NOT NULL)
);
CREATE TRIGGER trg_users_updated BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE credentials (
  user_id uuid NOT NULL,
  password_hash text NOT NULL,
  password_changed_at timestamptz NOT NULL DEFAULT now(),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_credentials PRIMARY KEY (user_id),
  CONSTRAINT fk_credentials_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE TRIGGER trg_credentials_updated BEFORE UPDATE ON credentials FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE refresh_tokens (
  id uuid NOT NULL,
  user_id uuid NOT NULL,
  family_id uuid NOT NULL,
  token_hash bytea NOT NULL,
  expires_at timestamptz NOT NULL,
  used_at timestamptz,
  revoked_at timestamptz,
  device_label varchar(80),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_refresh_tokens PRIMARY KEY (id),
  CONSTRAINT fk_refresh_tokens_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
  CONSTRAINT uq_refresh_tokens_token_hash UNIQUE (token_hash)
);
CREATE INDEX ix_refresh_tokens_user ON refresh_tokens USING btree (user_id);
CREATE INDEX ix_refresh_tokens_family ON refresh_tokens USING btree (family_id);
CREATE TABLE password_reset_tokens (
  id uuid NOT NULL,
  user_id uuid NOT NULL,
  token_hash bytea NOT NULL,
  expires_at timestamptz NOT NULL,
  used_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_password_reset_tokens PRIMARY KEY (id),
  CONSTRAINT fk_password_reset_tokens_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
  CONSTRAINT uq_password_reset_tokens_token_hash UNIQUE (token_hash)
);
CREATE INDEX ix_password_reset_tokens_user ON password_reset_tokens USING btree (user_id);
CREATE TABLE role_assignments (
  id uuid NOT NULL,
  user_id uuid NOT NULL,
  role user_role NOT NULL,
  granted_by uuid,
  granted_at timestamptz NOT NULL DEFAULT now(),
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_role_assignments PRIMARY KEY (id),
  CONSTRAINT fk_role_assignments_user_id FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
  CONSTRAINT fk_role_assignments_granted_by FOREIGN KEY (granted_by) REFERENCES users (id)
);
CREATE UNIQUE INDEX uq_role_assignments_1 ON role_assignments (user_id, role) WHERE revoked_at IS NULL;
CREATE TABLE verification_applications (
  id uuid NOT NULL,
  user_id uuid NOT NULL,
  role_requested verification_role NOT NULL,
  status verification_application NOT NULL DEFAULT 'PENDING',
  evidence jsonb NOT NULL,
  document_media_ids uuid[] NOT NULL DEFAULT '{}',
  licence_expiry date,
  decided_by uuid,
  decision_reason text,
  decided_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_verification_applications PRIMARY KEY (id),
  CONSTRAINT fk_verification_applications_user_id FOREIGN KEY (user_id) REFERENCES users (id),
  CONSTRAINT fk_verification_applications_decided_by FOREIGN KEY (decided_by) REFERENCES users (id)
);
CREATE INDEX ix_verification_applications_queue ON verification_applications USING btree (status, created_at) WHERE status = 'PENDING';
CREATE UNIQUE INDEX uq_verification_applications_1 ON verification_applications (user_id) WHERE status = 'PENDING';
CREATE TRIGGER trg_verification_applications_updated BEFORE UPDATE ON verification_applications FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE audit_log (
  id uuid NOT NULL,
  actor_id uuid,
  actor_role user_role,
  action varchar(60) NOT NULL,
  target_type varchar(40) NOT NULL,
  target_id varchar(80) NOT NULL,
  outcome varchar(20) NOT NULL,
  reason text,
  correlation_id varchar(40),
  source_service varchar(40) NOT NULL,
  occurred_at timestamptz NOT NULL DEFAULT now(),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_audit_log PRIMARY KEY (id, occurred_at),
  CONSTRAINT fk_audit_log_actor_id FOREIGN KEY (actor_id) REFERENCES users (id)
)
PARTITION BY RANGE (occurred_at);
CREATE INDEX ix_audit_log_actor_time ON audit_log USING btree (actor_id, occurred_at DESC);
CREATE INDEX ix_audit_log_target ON audit_log USING btree (target_type, target_id);
CREATE TABLE audit_log_default PARTITION OF audit_log DEFAULT;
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
