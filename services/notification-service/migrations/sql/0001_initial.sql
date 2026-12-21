-- Generated from AGN-DOC-09 for SVC-14 (notification-service). Do not edit by hand.
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE notification_type AS ENUM ('PRICE_ALERT', 'REPLY', 'VERIFICATION', 'DIAGNOSIS', 'MESSAGE', 'MODERATION', 'SECURITY');
CREATE TYPE user_role AS ENUM ('FARMER', 'EXPERT', 'DEALER', 'MODERATOR', 'ADMIN');
CREATE TYPE account AS ENUM ('ACTIVE', 'LOCKED', 'SUSPENDED', 'DELETED');
CREATE TYPE language AS ENUM ('EN', 'HI', 'KN', 'TE', 'TA');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE notifications (
  id uuid NOT NULL,
  user_id uuid NOT NULL,
  type notification_type NOT NULL,
  title varchar(120) NOT NULL,
  body varchar(400) NOT NULL,
  link varchar(200) NOT NULL,
  collapse_key varchar(80),
  count int NOT NULL DEFAULT 1,
  source_event_id uuid NOT NULL,
  read_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_notifications PRIMARY KEY (id),
  CONSTRAINT uq_notifications_2 UNIQUE (user_id, source_event_id)
);
CREATE INDEX ix_notifications_user_recent ON notifications USING btree (user_id, created_at DESC);
CREATE INDEX ix_notifications_unread ON notifications USING btree (user_id) WHERE read_at IS NULL;
CREATE UNIQUE INDEX uq_notifications_1 ON notifications (user_id, collapse_key) WHERE read_at IS NULL AND collapse_key IS NOT NULL;
CREATE TRIGGER trg_notifications_updated BEFORE UPDATE ON notifications FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE notification_preferences (
  user_id uuid NOT NULL,
  type notification_type NOT NULL,
  enabled boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_notification_preferences PRIMARY KEY (user_id, type)
);
CREATE TRIGGER trg_notification_preferences_updated BEFORE UPDATE ON notification_preferences FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE user_directory (
  user_id uuid NOT NULL,
  roles user_role[] NOT NULL DEFAULT '{}',
  status account NOT NULL DEFAULT 'ACTIVE',
  language language NOT NULL,
  district_code varchar(8),
  expertise_crop_codes varchar(30)[] NOT NULL DEFAULT '{}',
  median_first_reply_s int,
  identity_version int NOT NULL DEFAULT 0,
  profile_version int NOT NULL DEFAULT 0,
  source_event_time timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_user_directory PRIMARY KEY (user_id)
);
CREATE TRIGGER trg_user_directory_updated BEFORE UPDATE ON user_directory FOR EACH ROW EXECUTE FUNCTION set_updated_at();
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
