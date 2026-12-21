-- Generated from AGN-DOC-09 for SVC-11 (community-service). Do not edit by hand.
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE language AS ENUM ('EN', 'HI', 'KN', 'TE', 'TA');
CREATE TYPE community_content AS ENUM ('PUBLISHED', 'HELD', 'HIDDEN', 'DELETED');
CREATE TYPE vote_target AS ENUM ('POST', 'COMMENT');
CREATE TYPE report_target AS ENUM ('POST', 'COMMENT', 'MESSAGE', 'DEALER');
CREATE TYPE report_status AS ENUM ('OPEN', 'UPHELD', 'DISMISSED');
CREATE TYPE moderation_action AS ENUM ('HIDE', 'RESTORE', 'DISMISS', 'WARN', 'SUSPEND_24H', 'SUSPEND_7D', 'ESCALATE');
CREATE TYPE user_role AS ENUM ('FARMER', 'EXPERT', 'DEALER', 'MODERATOR', 'ADMIN');
CREATE TYPE account AS ENUM ('ACTIVE', 'LOCKED', 'SUSPENDED', 'DELETED');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE posts (
  id uuid NOT NULL,
  author_id uuid NOT NULL,
  title varchar(150) NOT NULL,
  body text NOT NULL,
  language language NOT NULL,
  crop_codes varchar(30)[] NOT NULL DEFAULT '{}',
  district_code varchar(8),
  image_media_ids uuid[] NOT NULL DEFAULT '{}',
  status community_content NOT NULL DEFAULT 'PUBLISHED',
  score int NOT NULL DEFAULT 0,
  comment_count int NOT NULL DEFAULT 0,
  verified_count smallint NOT NULL DEFAULT 0,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', coalesce(title,'') || ' ' || body)) STORED,
  edited_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_posts PRIMARY KEY (id)
);
CREATE INDEX ix_posts_feed_new ON posts USING btree (created_at DESC) WHERE status = 'PUBLISHED';
CREATE INDEX ix_posts_feed_top ON posts USING btree (score DESC, created_at DESC) WHERE status = 'PUBLISHED';
CREATE INDEX ix_posts_district ON posts USING btree (district_code, created_at DESC);
CREATE INDEX ix_posts_crops ON posts USING gin (crop_codes);
CREATE INDEX ix_posts_tsv ON posts USING gin (tsv);
CREATE INDEX ix_posts_held ON posts USING btree (created_at) WHERE status = 'HELD';
CREATE TRIGGER trg_posts_updated BEFORE UPDATE ON posts FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE comments (
  id uuid NOT NULL,
  post_id uuid NOT NULL,
  parent_id uuid,
  author_id uuid NOT NULL,
  body text NOT NULL,
  status community_content NOT NULL DEFAULT 'PUBLISHED',
  score int NOT NULL DEFAULT 0,
  verified_by uuid,
  verified_at timestamptz,
  edited_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_comments PRIMARY KEY (id),
  CONSTRAINT fk_comments_post_id FOREIGN KEY (post_id) REFERENCES posts (id) ON DELETE CASCADE,
  CONSTRAINT fk_comments_parent_id FOREIGN KEY (parent_id) REFERENCES comments (id) ON DELETE CASCADE
);
CREATE INDEX ix_comments_post ON comments USING btree (post_id, created_at);
CREATE INDEX ix_comments_parent ON comments USING btree (parent_id) WHERE parent_id IS NOT NULL;
CREATE TRIGGER trg_comments_updated BEFORE UPDATE ON comments FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE votes (
  user_id uuid NOT NULL,
  target_type vote_target NOT NULL,
  target_id uuid NOT NULL,
  value smallint NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_votes PRIMARY KEY (user_id, target_type, target_id),
  CONSTRAINT ck_votes_1 CHECK (value IN (-1, 1))
);
CREATE INDEX ix_votes_target ON votes USING btree (target_type, target_id);
CREATE TRIGGER trg_votes_updated BEFORE UPDATE ON votes FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE reports (
  id uuid NOT NULL,
  reporter_id uuid NOT NULL,
  target_type report_target NOT NULL,
  target_id uuid NOT NULL,
  reason varchar(40) NOT NULL,
  note text,
  status report_status NOT NULL DEFAULT 'OPEN',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_reports PRIMARY KEY (id),
  CONSTRAINT uq_reports_1 UNIQUE (reporter_id, target_type, target_id)
);
CREATE INDEX ix_reports_queue ON reports USING btree (status, created_at) WHERE status = 'OPEN';
CREATE INDEX ix_reports_target ON reports USING btree (target_type, target_id);
CREATE TRIGGER trg_reports_updated BEFORE UPDATE ON reports FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE moderation_actions (
  id uuid NOT NULL,
  moderator_id uuid NOT NULL,
  target_type report_target NOT NULL,
  target_id uuid NOT NULL,
  author_id uuid NOT NULL,
  action moderation_action NOT NULL,
  reason text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_moderation_actions PRIMARY KEY (id)
);
CREATE INDEX ix_moderation_actions_author_recent ON moderation_actions USING btree (author_id, created_at DESC);
CREATE TABLE post_translations (
  post_id uuid NOT NULL,
  language language NOT NULL,
  title text NOT NULL,
  body text NOT NULL,
  model_version varchar(40) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_post_translations PRIMARY KEY (post_id, language),
  CONSTRAINT fk_post_translations_post_id FOREIGN KEY (post_id) REFERENCES posts (id) ON DELETE CASCADE
);
CREATE TRIGGER trg_post_translations_updated BEFORE UPDATE ON post_translations FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE blocked_terms (
  id uuid NOT NULL,
  term varchar(80) NOT NULL,
  language language NOT NULL,
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_blocked_terms PRIMARY KEY (id)
);
CREATE TRIGGER trg_blocked_terms_updated BEFORE UPDATE ON blocked_terms FOR EACH ROW EXECUTE FUNCTION set_updated_at();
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
