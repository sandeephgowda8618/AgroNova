-- Generated from AGN-DOC-09 for SVC-12 (dealer-service). Do not edit by hand.
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
CREATE TYPE dealer_status AS ENUM ('ACTIVE', 'HIDDEN');
CREATE TYPE dealer_category AS ENUM ('SEED', 'FERTILISER', 'PESTICIDE', 'EQUIPMENT');
CREATE TYPE user_role AS ENUM ('FARMER', 'EXPERT', 'DEALER', 'MODERATOR', 'ADMIN');
CREATE TYPE account AS ENUM ('ACTIVE', 'LOCKED', 'SUSPENDED', 'DELETED');
CREATE TYPE language AS ENUM ('EN', 'HI', 'KN', 'TE', 'TA');
CREATE TYPE outbox_record AS ENUM ('PENDING', 'PUBLISHED');
CREATE TYPE consumed_event AS ENUM ('RECEIVED', 'PROCESSED', 'RETRYING', 'DEAD_LETTERED');
CREATE TABLE district_centroids (
  district_code varchar(8) NOT NULL,
  centroid geography(Point,4326) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_district_centroids PRIMARY KEY (district_code)
);
CREATE TRIGGER trg_district_centroids_updated BEFORE UPDATE ON district_centroids FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE dealers (
  id uuid NOT NULL,
  user_id uuid NOT NULL,
  shop_name varchar(120) NOT NULL,
  address text NOT NULL,
  district_code varchar(8) NOT NULL,
  location geography(Point,4326) NOT NULL,
  opening_hours jsonb,
  photo_media_ids uuid[] NOT NULL DEFAULT '{}',
  licence_numbers jsonb NOT NULL,
  verification_expires_at date,
  rating_sum int NOT NULL DEFAULT 0,
  rating_count int NOT NULL DEFAULT 0,
  bayes_rating numeric(3,2) NOT NULL DEFAULT 3.50,
  status dealer_status NOT NULL DEFAULT 'ACTIVE',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_dealers PRIMARY KEY (id),
  CONSTRAINT uq_dealers_user_id UNIQUE (user_id),
  CONSTRAINT fk_dealers_district_code FOREIGN KEY (district_code) REFERENCES district_centroids (district_code)
);
CREATE INDEX ix_dealers_location ON dealers USING gist (location);
CREATE INDEX ix_dealers_district ON dealers USING btree (district_code);
CREATE TRIGGER trg_dealers_updated BEFORE UPDATE ON dealers FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE dealer_categories (
  dealer_id uuid NOT NULL,
  category dealer_category NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_dealer_categories PRIMARY KEY (dealer_id, category),
  CONSTRAINT fk_dealer_categories_dealer_id FOREIGN KEY (dealer_id) REFERENCES dealers (id) ON DELETE CASCADE
);
CREATE INDEX ix_dealer_categories_category ON dealer_categories USING btree (category);
CREATE TABLE reviews (
  id uuid NOT NULL,
  dealer_id uuid NOT NULL,
  farmer_id uuid NOT NULL,
  rating smallint NOT NULL,
  text varchar(1000),
  edited_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_reviews PRIMARY KEY (id),
  CONSTRAINT fk_reviews_dealer_id FOREIGN KEY (dealer_id) REFERENCES dealers (id),
  CONSTRAINT uq_reviews_1 UNIQUE (dealer_id, farmer_id),
  CONSTRAINT ck_reviews_2 CHECK (rating BETWEEN 1 AND 5)
);
CREATE INDEX ix_reviews_dealer_recent ON reviews USING btree (dealer_id, created_at DESC);
CREATE TRIGGER trg_reviews_updated BEFORE UPDATE ON reviews FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE review_replies (
  review_id uuid NOT NULL,
  text varchar(1000) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  row_version int NOT NULL DEFAULT 1,
  CONSTRAINT pk_review_replies PRIMARY KEY (review_id),
  CONSTRAINT fk_review_replies_review_id FOREIGN KEY (review_id) REFERENCES reviews (id) ON DELETE CASCADE
);
CREATE TRIGGER trg_review_replies_updated BEFORE UPDATE ON review_replies FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TABLE inquiries (
  id uuid NOT NULL,
  dealer_id uuid NOT NULL,
  farmer_id uuid NOT NULL,
  category dealer_category NOT NULL,
  district_code varchar(8) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_inquiries PRIMARY KEY (id),
  CONSTRAINT fk_inquiries_dealer_id FOREIGN KEY (dealer_id) REFERENCES dealers (id)
);
CREATE INDEX ix_inquiries_dealer ON inquiries USING btree (dealer_id, created_at);
CREATE INDEX ix_inquiries_demand ON inquiries USING btree (district_code, category, created_at);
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
