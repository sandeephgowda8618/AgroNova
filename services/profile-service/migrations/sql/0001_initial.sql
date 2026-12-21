-- Generated from AGN-DOC-09 for SVC-03 (profile-service). Do not edit by hand.
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE language AS ENUM ('EN', 'HI', 'KN', 'TE', 'TA');
CREATE TYPE user_role AS ENUM ('FARMER', 'EXPERT', 'DEALER', 'MODERATOR', 'ADMIN');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE crops (
  code varchar(30) NOT NULL,
  names jsonb NOT NULL,
  in_disease_scope boolean NOT NULL DEFAULT false,
  in_market_scope boolean NOT NULL DEFAULT false,
  agmarknet_commodity_id int,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_crops PRIMARY KEY (code)
);
CREATE TRIGGER trg_crops_updated BEFORE UPDATE ON crops FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE districts (
  code varchar(8) NOT NULL,
  state_code varchar(4) NOT NULL,
  names jsonb NOT NULL,
  centroid geography(Point,4326) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_districts PRIMARY KEY (code)
);
CREATE TRIGGER trg_districts_updated BEFORE UPDATE ON districts FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE profiles (
  user_id uuid NOT NULL,
  display_name varchar(80) NOT NULL,
  preferred_language language NOT NULL DEFAULT 'EN',
  district_code varchar(8),
  location geography(Point,4326),
  share_exact_location boolean NOT NULL DEFAULT false,
  land_size_acres numeric(8,2),
  roles user_role[] NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_profiles PRIMARY KEY (user_id),
  CONSTRAINT fk_profiles_district_code FOREIGN KEY (district_code) REFERENCES districts (code)
);
CREATE INDEX ix_profiles_district ON profiles USING btree (district_code);
CREATE INDEX ix_profiles_location ON profiles USING gist (location) WHERE location IS NOT NULL;
CREATE TRIGGER trg_profiles_updated BEFORE UPDATE ON profiles FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE profile_crops (
  user_id uuid NOT NULL,
  crop_code varchar(30) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_profile_crops PRIMARY KEY (user_id, crop_code),
  CONSTRAINT fk_profile_crops_user_id FOREIGN KEY (user_id) REFERENCES profiles (user_id) ON DELETE CASCADE,
  CONSTRAINT fk_profile_crops_crop_code FOREIGN KEY (crop_code) REFERENCES crops (code)
);
CREATE INDEX ix_profile_crops_crop ON profile_crops USING btree (crop_code);
CREATE TABLE expert_expertise (
  user_id uuid NOT NULL,
  crop_code varchar(30) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_expert_expertise PRIMARY KEY (user_id, crop_code),
  CONSTRAINT fk_expert_expertise_user_id FOREIGN KEY (user_id) REFERENCES profiles (user_id) ON DELETE CASCADE,
  CONSTRAINT fk_expert_expertise_crop_code FOREIGN KEY (crop_code) REFERENCES crops (code)
);
CREATE INDEX ix_expert_expertise_crop ON expert_expertise USING btree (crop_code);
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
