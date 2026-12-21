-- RC-009: licence verification outcome per dealer user. identity.verification.decided.v1 can arrive before the
-- dealer has created a shop listing, and dealers has no row to hold it until then.
CREATE TABLE dealer_verifications (
  user_id uuid NOT NULL,
  application_id uuid NOT NULL,
  decision varchar(10) NOT NULL,
  licence_expiry date,
  categories dealer_category[] NOT NULL DEFAULT '{}',
  decided_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_dealer_verifications PRIMARY KEY (user_id),
  CONSTRAINT ck_dealer_verifications_decision CHECK (decision IN ('approved', 'rejected'))
);
