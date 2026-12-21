-- Generated from AGN-DOC-09 for SVC-13 (messaging-service). Do not edit by hand.
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE conversation_kind AS ENUM ('DIRECT', 'GROUP');
CREATE TYPE participant_role AS ENUM ('OWNER', 'ADMIN', 'MEMBER');
CREATE TYPE message_type AS ENUM ('TEXT', 'IMAGE', 'VOICE', 'DIAGNOSIS_SHARE', 'DEALER_CARD');
CREATE TYPE message AS ENUM ('ACTIVE', 'EDITED', 'DELETED');
CREATE TYPE language AS ENUM ('EN', 'HI', 'KN', 'TE', 'TA');
CREATE TYPE user_role AS ENUM ('FARMER', 'EXPERT', 'DEALER', 'MODERATOR', 'ADMIN');
CREATE TYPE account AS ENUM ('ACTIVE', 'LOCKED', 'SUSPENDED', 'DELETED');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE conversations (
  id uuid NOT NULL,
  kind conversation_kind NOT NULL,
  direct_key varchar(80),
  title varchar(80),
  created_by uuid NOT NULL,
  context jsonb,
  last_seq bigint NOT NULL DEFAULT 0,
  last_message_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_conversations PRIMARY KEY (id),
  CONSTRAINT uq_conversations_direct_key UNIQUE (direct_key)
);
CREATE INDEX ix_conversations_recent ON conversations USING btree (last_message_at DESC);
CREATE TRIGGER trg_conversations_updated BEFORE UPDATE ON conversations FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE participants (
  conversation_id uuid NOT NULL,
  user_id uuid NOT NULL,
  role participant_role NOT NULL,
  last_delivered_seq bigint NOT NULL DEFAULT 0,
  last_read_seq bigint NOT NULL DEFAULT 0,
  joined_at timestamptz NOT NULL DEFAULT now(),
  left_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_participants PRIMARY KEY (conversation_id, user_id),
  CONSTRAINT fk_participants_conversation_id FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE
);
CREATE INDEX ix_participants_user ON participants USING btree (user_id) WHERE left_at IS NULL;
CREATE TRIGGER trg_participants_updated BEFORE UPDATE ON participants FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE messages (
  id uuid NOT NULL,
  conversation_id uuid NOT NULL,
  seq bigint NOT NULL,
  sender_id uuid NOT NULL,
  client_message_id uuid NOT NULL,
  type message_type NOT NULL,
  text varchar(4000),
  media_id uuid,
  card jsonb,
  status message NOT NULL DEFAULT 'ACTIVE',
  transcript text,
  transcript_language language,
  sent_at timestamptz NOT NULL DEFAULT now(),
  edited_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_messages PRIMARY KEY (id),
  CONSTRAINT fk_messages_conversation_id FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE,
  CONSTRAINT uq_messages_1 UNIQUE (conversation_id, seq),
  CONSTRAINT uq_messages_2 UNIQUE (conversation_id, sender_id, client_message_id)
);
CREATE INDEX ix_messages_sender ON messages USING btree (sender_id, sent_at);
CREATE TRIGGER trg_messages_updated BEFORE UPDATE ON messages FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE message_edits (
  id uuid NOT NULL,
  message_id uuid NOT NULL,
  previous_text text NOT NULL,
  edited_at timestamptz NOT NULL DEFAULT now(),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_message_edits PRIMARY KEY (id),
  CONSTRAINT fk_message_edits_message_id FOREIGN KEY (message_id) REFERENCES messages (id) ON DELETE CASCADE
);
CREATE INDEX ix_message_edits_message ON message_edits USING btree (message_id);
CREATE INDEX ix_message_edits_age ON message_edits USING btree (edited_at);
CREATE TABLE blocks (
  blocker_id uuid NOT NULL,
  blocked_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_blocks PRIMARY KEY (blocker_id, blocked_id)
);
CREATE INDEX ix_blocks_blocked ON blocks USING btree (blocked_id);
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
