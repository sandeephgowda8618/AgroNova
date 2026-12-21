"""AGN-DOC-10 query catalogue: single source for the PDF and for validate_queries.py.
Each query: id, title, svc, traces, statements [sql], params [[expr,...] per statement], expect [index names],
kind ('read'|'write'), spatial (True = needs PostGIS), notes."""

Q = []


def q(id, title, svc, traces, sql, params=None, expect=(), kind="read", spatial=False, notes=""):
    sqls = sql if isinstance(sql, list) else [sql]
    ps = params if (params and isinstance(params[0], list)) else [params or []]
    Q.append(dict(id=id, title=title, svc=svc, traces=traces, sql=[s.strip() for s in sqls], params=ps, expect=list(expect),
                  kind=kind, spatial=spatial, notes=notes))


U1 = "(SELECT id FROM users OFFSET 77 LIMIT 1)"

# ============================== identity / profile (IDN)
q("Q-IDN-001", "Find account by login identifier", "SVC-02", "FR-IDN-002; BR-IDN-001",
  "SELECT id, status, locked_until, failed_login_count FROM users WHERE email = $1::citext OR mobile_e164 = $2::varchar",
  ["'USER77@example.in'", "'+919000000077'"], ["uq_users_email", "uq_users_mobile_e164"])
q("Q-IDN-002", "Record a failed login and lock after five", "SVC-02", "BR-IDN-006; UC-IDN-02",
  """UPDATE users SET failed_login_count = failed_login_count + 1,
       locked_until = CASE WHEN failed_login_count + 1 >= 5 THEN now() + interval '15 minutes' ELSE locked_until END
 WHERE id = $1::uuid RETURNING failed_login_count, locked_until""", [U1], ["pk_users"], kind="write")
q("Q-IDN-003", "Consume a refresh token (single use)", "SVC-02", "BR-IDN-003; SD-09",
  """UPDATE refresh_tokens SET used_at = now()
 WHERE token_hash = $1::bytea AND used_at IS NULL AND revoked_at IS NULL AND expires_at > now()
 RETURNING user_id, family_id""", ["(SELECT token_hash FROM refresh_tokens LIMIT 1)"], ["uq_refresh_tokens_token_hash"], kind="write",
  notes="Zero rows for a known token_hash with used_at set means reuse: run Q-IDN-004 for its family.")
q("Q-IDN-004", "Revoke a whole token family on reuse", "SVC-02", "BR-IDN-003; SD-09",
  "UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = $1::uuid AND revoked_at IS NULL",
  ["(SELECT family_id FROM refresh_tokens LIMIT 1)"], ["ix_refresh_tokens_family"], kind="write")
q("Q-IDN-005", "Current roles of a user", "SVC-02", "FR-IDN-006",
  "SELECT role FROM role_assignments WHERE user_id = $1::uuid AND revoked_at IS NULL", [U1], ["uq_role_assignments_1"],
  notes="Served by the partial unique index on active roles; validation showed a separate user_id index was redundant, so it was removed from AGN-DOC-09.")
q("Q-IDN-006", "Verification queue, oldest first", "SVC-02", "UC-IDN-05; API-02-011",
  "SELECT id, user_id, role_requested, created_at FROM verification_applications WHERE status = 'PENDING' ORDER BY created_at LIMIT $1::int",
  ["50"], ["ix_verification_applications_queue"])
q("Q-IDN-007", "Audit entries of an actor (partition-pruned)", "SVC-02", "FR-IDN-010; API-02-016",
  """SELECT action, target_type, target_id, outcome, occurred_at FROM audit_log
 WHERE actor_id = $1::uuid AND occurred_at >= $2::timestamptz ORDER BY occurred_at DESC LIMIT 50""",
  [U1, "now() - interval '30 days'"], ["ix_audit_log_actor_time"])
q("Q-IDN-008", "Experts for a crop, own district first (ListExperts)", "SVC-03", "BR-MSG-008; UC-DIS-03",
  """SELECT p.user_id, p.district_code FROM expert_expertise e JOIN profiles p USING (user_id)
 WHERE e.crop_code = $1::varchar AND 'EXPERT' = ANY (p.roles)
 ORDER BY (p.district_code = $2::varchar) DESC LIMIT 20""", ["'tomato'", "'D5'"], ["pk_profiles"],
  notes="With ~500 experts locally the planner scans expert_expertise; ix_expert_expertise_crop takes over as the table grows.")

# ============================== assistant / knowledge (AST)
S1 = "(SELECT id FROM sessions OFFSET 10 LIMIT 1)"
q("Q-AST-001", "Recent turns for session context", "SVC-04", "BR-AST-004; FR-AST-005",
  "SELECT seq, question_text, answer_text FROM turns WHERE session_id = $1::uuid ORDER BY seq DESC LIMIT 10", [S1], ["uq_turns_1"])
q("Q-AST-002", "Append a turn with the next sequence number", "SVC-04", "FR-AST-005; UC-AST-01",
  """INSERT INTO turns (id, session_id, seq, input_mode, question_text, question_language, outcome)
 SELECT gen_random_uuid(), $1::uuid, coalesce(max(seq), 0) + 1, 'TEXT', $2::text, 'KN', 'ANSWERED' FROM turns WHERE session_id = $1::uuid
 RETURNING seq""", [S1, "'next question'"], ["uq_turns_1"], kind="write",
  notes="A session belongs to one user and is answered one turn at a time; the unique (session_id, seq) constraint rejects a concurrent duplicate, which the service retries.")
q("Q-AST-003", "Low-rated answers for expert review", "SVC-04", "FR-AST-012; API-04-008",
  """SELECT r.turn_id, t.question_text, t.answer_text, r.reason FROM ratings r JOIN turns t ON t.id = r.turn_id
 WHERE r.helpful = false ORDER BY r.created_at DESC LIMIT 50""", [], ["ix_ratings_low"])
q("Q-AST-004", "Purge sessions idle for 180 days", "SVC-04", "BR-AST-004",
  "DELETE FROM sessions WHERE last_active_at < now() - interval '180 days'", [], ["ix_sessions_age"], kind="write",
  notes="Turns, citations, ratings and tool calls are removed by ON DELETE CASCADE.")
EMB = "(SELECT embedding FROM chunks OFFSET 33 LIMIT 1)"
IV = "'00000000-0000-0000-0000-00000000a001'"
q("Q-AST-005", "Vector search (top 50 by cosine distance)", "SVC-05", "FR-AST-003; MDL-02",
  """SELECT id, document_id, 1 - (embedding <=> $1::vector) AS similarity FROM chunks
 WHERE index_version_id = $2::uuid ORDER BY embedding <=> $1::vector LIMIT 50""", [EMB, IV], ["ix_chunks_embedding"],
  notes="With a single active index version the filter keeps the HNSW path; pgvector 0.8 iterative scans (hnsw.iterative_scan) cover selective filters.")
q("Q-AST-006", "Lexical search (top 50)", "SVC-05", "FR-AST-003",
  """SELECT c.id, ts_rank_cd(c.tsv, query) AS rank FROM chunks c, plainto_tsquery('simple', $1::text) query
 WHERE c.tsv @@ query AND c.index_version_id = $2::uuid ORDER BY rank DESC LIMIT 50""", ["'late blight fungicide'", IV], ["ix_chunks_tsv"],
  notes="Ranking function is provisional; AGN-DOC-14 decides between ts_rank_cd and an in-application BM25 (OQ-DB-01).")
q("Q-AST-007", "Hybrid retrieval with reciprocal rank fusion", "SVC-05", "FR-AST-003; BR-AST-001",
  """WITH v AS (SELECT id, row_number() OVER (ORDER BY embedding <=> $1::vector) AS r FROM chunks
            WHERE index_version_id = $3::uuid ORDER BY embedding <=> $1::vector LIMIT 50),
      l AS (SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, query) DESC) AS r
            FROM chunks c, plainto_tsquery('simple', $2::text) query
            WHERE c.tsv @@ query AND c.index_version_id = $3::uuid LIMIT 50)
 SELECT coalesce(v.id, l.id) AS chunk_id, coalesce(1.0 / (60 + v.r), 0) + coalesce(1.0 / (60 + l.r), 0) AS rrf
 FROM v FULL JOIN l ON v.id = l.id ORDER BY rrf DESC LIMIT 30""", [EMB, "'late blight fungicide'", IV], ["ix_chunks_embedding", "ix_chunks_tsv"],
  notes="The 30 fused candidates go to the reranker (MDL-03); BR-AST-001 is applied to reranker scores.")
q("Q-AST-008", "Guidance passages for a diagnosed disease", "SVC-05", "FR-DIS-006; SD-03",
  """SELECT c.id, c.text, d.title, d.publisher FROM chunks c JOIN documents d ON d.id = c.document_id
 WHERE d.status = 'INDEXED' AND d.disease_codes @> ARRAY[$1::varchar] AND c.language = $2::language
 ORDER BY c.embedding <=> $3::vector LIMIT 5""", ["'tomato.late_blight'", "'EN'", EMB], [],
  notes="The disease filter narrows to a few documents first (GIN on disease_codes once the corpus is large; a scan of the 200-document local corpus is cheaper), then distances are computed only for their chunks.")

# ============================== disease (DIS)
DU = "(SELECT user_id FROM diagnoses OFFSET 5 LIMIT 1)"
q("Q-DIS-001", "Diagnosis history page (keyset)", "SVC-08", "FR-DIS-007; API-08-002",
  """SELECT id, status, top_class_code, top_probability, created_at FROM diagnoses
 WHERE user_id = $1::uuid AND (created_at, id) < ($2::timestamptz, $3::uuid) ORDER BY created_at DESC, id DESC LIMIT 20""",
  [DU, "now()", "'ffffffff-ffff-ffff-ffff-ffffffffffff'"], ["ix_diagnoses_user_recent"])
q("Q-DIS-002", "Recover diagnoses stuck in the queue", "SVC-08", "FR-DIS-010; ST-05",
  """SELECT id FROM diagnoses WHERE status IN ('QUEUED', 'PROCESSING') AND created_at < now() - interval '5 minutes'
 ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 100""", [], ["ix_diagnoses_pending"], kind="write")
q("Q-DIS-003", "Active model version", "SVC-08", "FR-DIS-011",
  "SELECT id, version, thresholds FROM model_versions WHERE model_name = $1::varchar AND status = 'ACTIVE'", ["'leaf-classifier'"], [],
  notes="Tiny table; a sequential scan is expected and correct. uq_model_versions_2 guarantees at most one row.")
q("Q-DIS-004", "Promote a model version (two statements, one transaction)", "SVC-08", "BR-DIS-005; SD-13",
  ["UPDATE model_versions SET status = 'PREVIOUS', updated_at = now() WHERE model_name = $1::varchar AND status = 'ACTIVE'",
   "UPDATE model_versions SET status = 'ACTIVE', promoted_at = now(), promoted_by = $2::uuid WHERE model_name = $1::varchar AND version = $3::varchar AND status = 'CANDIDATE' RETURNING id"],
  [["'leaf-classifier'"], ["'leaf-classifier'", "gen_random_uuid()", "'1.2.0'"]], [], kind="write",
  notes="Demote first, then promote: the partial unique index on ACTIVE is checked per row, so a single statement could fail transiently.")
q("Q-DIS-005", "Export expert-labelled, consented images for retraining", "SVC-08", "BR-DIS-004; FR-DIS-009",
  """SELECT d.media_id, l.class_code FROM labels l JOIN diagnoses d ON d.id = l.diagnosis_id
 JOIN training_consents c ON c.user_id = d.user_id AND c.consented WHERE l.labeller_role = 'EXPERT'""", [], [],
  notes="Bulk export: hash joins over full scans are the expected, efficient plan.")

# ============================== market data / forecasting (MKT)
RUN = "'00000000-0000-0000-0000-00000000b001'"
q("Q-MKT-001", "Idempotent upsert with revision capture", "SVC-09", "BR-MKT-002; FR-MKT-004; NFR-MKT-REL-001",
  """WITH prev AS (
   SELECT id, trade_date, revision, min_price, max_price, modal_price, arrivals_tonnes FROM price_observations
   WHERE trade_date = $1::date AND market_id = $2::int AND commodity_id = $3::int AND variety = $4::varchar AND grade = $5::varchar FOR UPDATE),
 up AS (
   INSERT INTO price_observations (trade_date, market_id, commodity_id, variety, grade, min_price, max_price, modal_price, arrivals_tonnes, source, run_id)
   VALUES ($1::date, $2::int, $3::int, $4::varchar, $5::varchar, $6::numeric, $7::numeric, $8::numeric, $9::numeric, 'API', $10::uuid)
   ON CONFLICT (trade_date, market_id, commodity_id, variety, grade) DO UPDATE
     SET min_price = EXCLUDED.min_price, max_price = EXCLUDED.max_price, modal_price = EXCLUDED.modal_price,
         arrivals_tonnes = EXCLUDED.arrivals_tonnes, revision = price_observations.revision + 1, run_id = EXCLUDED.run_id
     WHERE (price_observations.min_price, price_observations.max_price, price_observations.modal_price, price_observations.arrivals_tonnes)
           IS DISTINCT FROM (EXCLUDED.min_price, EXCLUDED.max_price, EXCLUDED.modal_price, EXCLUDED.arrivals_tonnes)
   RETURNING id, trade_date, revision),
 rev AS (
   INSERT INTO price_observation_revisions (observation_id, trade_date, revision, previous_values, run_id)
   SELECT p.id, p.trade_date, p.revision, jsonb_build_object('min', p.min_price, 'max', p.max_price, 'modal', p.modal_price, 'arrivals', p.arrivals_tonnes), $10::uuid
   FROM prev p JOIN up u ON u.id = p.id RETURNING 1)
 SELECT u.id, u.revision, NOT EXISTS (SELECT 1 FROM prev) AS inserted, (SELECT count(*) FROM rev) AS revisions FROM up u""",
  ["'2026-12-18'", "3", "78", "'Local'", "'FAQ'", "1100", "2600", "1950", "12.5", RUN], ["uq_price_observations_1"], kind="write",
  notes="No row returned means the source value was unchanged: nothing written and no event published (BR-MKT-002).")
q("Q-MKT-002", "Latest series values for day and week change", "SVC-09", "FR-MKT-005; UC-MKT-03",
  """SELECT trade_date,
        round(sum(modal_price * coalesce(arrivals_tonnes, 1)) / sum(coalesce(arrivals_tonnes, 1)), 2) AS modal
 FROM price_observations WHERE commodity_id = $1::int AND market_id = $2::int AND trade_date >= current_date - 21
 GROUP BY trade_date ORDER BY trade_date DESC LIMIT 7""", ["78", "3"], ["ix_price_observations_series"],
  notes="Series value per trade date = arrivals-weighted mean of modal prices across varieties and grades (simple mean when arrivals are missing); AGN-DOC-17 confirms.")
q("Q-MKT-003", "Weekly or monthly history aggregation", "SVC-09", "FR-MKT-006; API-09-004",
  """SELECT date_trunc('week', trade_date)::date AS period,
        round(sum(modal_price * coalesce(arrivals_tonnes, 1)) / sum(coalesce(arrivals_tonnes, 1)), 2) AS modal,
        sum(arrivals_tonnes) AS arrivals
 FROM price_observations WHERE commodity_id = $1::int AND market_id = $2::int AND trade_date BETWEEN $3::date AND $4::date
 GROUP BY 1 ORDER BY 1""", ["78", "3", "'2025-01-01'", "'2026-12-19'"], ["ix_price_observations_series"],
  notes="Partition pruning limits the scan to the 2025 and 2026 partitions. With granularity weekly or monthly, the same query serves the GetSeries gRPC export for training.")
q("Q-MKT-004", "Compare one commodity across in-scope markets (latest price)", "SVC-09", "FR-MKT-007; UC-MKT-04",
  """SELECT DISTINCT ON (p.market_id) p.market_id, m.code, p.trade_date, p.modal_price
 FROM price_observations p JOIN markets m ON m.id = p.market_id
 WHERE p.commodity_id = $1::int AND m.in_scope AND p.trade_date >= current_date - 14
 ORDER BY p.market_id, p.trade_date DESC""", ["78"], ["ix_price_observations_series"])
q("Q-MKT-005", "Distance from the user to each market", "SVC-09", "FR-MKT-007",
  """SELECT m.id, ST_Distance(m.location, ST_MakePoint($1::float8, $2::float8)::geography) / 1000 AS km
 FROM markets m WHERE m.in_scope ORDER BY km""", ["75.12", "15.36"], ["ix_markets_location"], spatial=True)
q("Q-MKT-006", "Trigger alerts crossed by a new price", "SVC-09", "BR-MKT-004; UC-MKT-06",
  """UPDATE alerts SET status = 'TRIGGERED', triggered_at = now(), last_price = $2::numeric
 WHERE series_id = $1::varchar AND status = 'ARMED' AND expires_at > now()
   AND ((direction = 'ABOVE' AND $2::numeric >= threshold) OR (direction = 'BELOW' AND $2::numeric <= threshold))
 RETURNING id, user_id, direction, threshold""", ["'tomato:KA-m3:modal'", "1900"], ["ix_alerts_armed"], kind="write",
  notes="Each returned row produces one market.alert.triggered.v1 through the outbox in the same transaction.")
q("Q-MKT-007", "Re-arm alerts after 2% hysteresis", "SVC-09", "BR-MKT-004",
  """UPDATE alerts SET status = 'ARMED', last_price = $2::numeric
 WHERE series_id = $1::varchar AND status = 'TRIGGERED'
   AND ((direction = 'ABOVE' AND $2::numeric < threshold * 0.98) OR (direction = 'BELOW' AND $2::numeric > threshold * 1.02))""",
  ["'tomato:KA-m3:modal'", "1500"], ["ix_alerts_armed"], kind="write")
q("Q-MKT-008", "Mark stale series (more than 2 trading days)", "SVC-09", "BR-MKT-003; FR-MKT-014",
  """UPDATE series s SET is_stale = (
   SELECT count(*) FROM generate_series(s.last_date + 1, current_date, interval '1 day') d
   WHERE extract(dow FROM d) <> 0
     AND NOT EXISTS (SELECT 1 FROM market_holidays h WHERE h.market_id = s.market_id AND h.holiday_date = d::date)) > 2
 WHERE s.last_date IS NOT NULL""", [], [], kind="write",
  notes="Runs after each ingestion over ~100 series; a full scan of series is expected.")
q("Q-MKT-009", "Open quarantine records", "SVC-09", "FR-MKT-003; API-09-013",
  "SELECT id, run_id, failed_check, raw FROM quarantine WHERE resolved_at IS NULL ORDER BY created_at LIMIT 100", [], ["ix_quarantine_open"])
q("Q-MKT-010", "Current forecast for a series", "SVC-09", "FR-MKT-009, 012; API-09-006",
  "SELECT model, model_version, trained_at, mase, baseline, horizon FROM forecasts_read WHERE series_id = $1::varchar AND granularity = $2::granularity",
  ["'tomato:KA-m3:modal'", "'WEEKLY'"], [],
  notes="About 100 rows; a sequential scan is cheaper than the primary-key index at this size.")
q("Q-MKT-011", "Publish a new current forecast (two statements, one transaction)", "SVC-10", "BR-MKT-005; UC-MKT-07",
  ["UPDATE forecasts SET is_current = false WHERE series_id = $1::varchar AND granularity = $2::granularity AND is_current",
   """INSERT INTO forecasts (id, series_id, granularity, selection_id, status, model_version, mlflow_run_id, horizon, is_current, published_at)
 SELECT gen_random_uuid(), $1::varchar, $2::granularity, $3::uuid, 'PUBLISHED', '1.1.0', 'run-x', '[]', true, now() RETURNING id"""],
  [["'tomato:KA-m3:modal'", "'WEEKLY'"], ["'tomato:KA-m3:modal'", "'WEEKLY'", "(SELECT id FROM model_selections LIMIT 1)"]],
  [], kind="write",
  notes="uq_forecasts_1 (partial unique on is_current) guarantees one current forecast; an INSERT does not scan, so no index appears in its plan.")
q("Q-MKT-012", "Count a dealer inquiry into weekly demand", "SVC-10", "FR-MKT-016; BR-MKT-006",
  """INSERT INTO demand_signals (district_code, category, week_start, inquiry_count)
 VALUES ($1::varchar, $2::dealer_category, date_trunc('week', $3::timestamptz)::date, 1)
 ON CONFLICT (district_code, category, week_start) DO UPDATE SET inquiry_count = demand_signals.inquiry_count + 1, updated_at = now()""",
  ["'D7'", "'SEED'", "now()"], ["pk_demand_signals"], kind="write")
q("Q-MKT-013", "Share of zero weeks in the last 104 (intermittency)", "SVC-10", "BR-MKT-006",
  """SELECT avg((coalesce(s.inquiry_count, 0) = 0)::int) AS zero_share
 FROM generate_series(date_trunc('week', current_date)::date - 103 * 7, date_trunc('week', current_date)::date, interval '7 days') w
 LEFT JOIN demand_signals s ON s.week_start = w::date AND s.district_code = $1::varchar AND s.category = $2::dealer_category""",
  ["'D7'", "'SEED'"], ["pk_demand_signals"],
  notes="≥ 0.30 classifies the series as intermittent. Arrival series apply the same rule to weekly arrivals from GetSeries.")

# ============================== community (COM)
q("Q-COM-001", "Newest feed page (keyset)", "SVC-11", "FR-COM-004; API-11-002",
  """SELECT id, title, score, comment_count, created_at FROM posts
 WHERE status = 'PUBLISHED' AND created_at < $1::timestamptz ORDER BY created_at DESC LIMIT 20""", ["now() - interval '3 days'"], ["ix_posts_feed_new"])
q("Q-COM-002", "Top posts for a crop", "SVC-11", "FR-COM-004",
  """SELECT id, title, score, created_at FROM posts
 WHERE status = 'PUBLISHED' AND crop_codes && $1::varchar[] ORDER BY score DESC, created_at DESC LIMIT 20""", ["ARRAY['maize']"], ["ix_posts_feed_top"])
q("Q-COM-003", "Full-text search of posts", "SVC-11", "FR-COM-005; API-11-003",
  """SELECT id, title, ts_rank_cd(tsv, query) AS rank FROM posts, websearch_to_tsquery('simple', $1::text) query
 WHERE tsv @@ query AND status = 'PUBLISHED' ORDER BY rank DESC LIMIT 20""", ["'blight yellow'"], ["ix_posts_tsv"])
q("Q-COM-004", "Set or change a vote and adjust the score", "SVC-11", "BR-COM-002; FR-COM-003",
  """WITH old AS (SELECT value FROM votes WHERE user_id = $1::uuid AND target_type = 'POST' AND target_id = $2::uuid),
      up AS (INSERT INTO votes (user_id, target_type, target_id, value) VALUES ($1::uuid, 'POST', $2::uuid, $3::smallint)
             ON CONFLICT (user_id, target_type, target_id) DO UPDATE SET value = EXCLUDED.value, updated_at = now() RETURNING value)
 UPDATE posts SET score = score + (SELECT value FROM up) - coalesce((SELECT value FROM old), 0) WHERE id = $2::uuid AND author_id <> $1::uuid
 RETURNING score""", ["gen_random_uuid()", "(SELECT id FROM posts OFFSET 9 LIMIT 1)", "1"], ["pk_votes", "pk_posts"], kind="write",
  notes="Voting the same way again is handled by DELETE … RETURNING value and subtracting it. The author check enforces no self-vote.")
q("Q-COM-005", "Distinct reporters in 24 hours (auto-hide check)", "SVC-11", "BR-COM-005; UC-COM-06",
  """SELECT count(DISTINCT reporter_id) FROM reports
 WHERE target_type = $1::report_target AND target_id = $2::uuid AND created_at > now() - interval '24 hours'""",
  ["'POST'", "(SELECT target_id FROM reports LIMIT 1)"], ["ix_reports_target"], notes="≥ 3 sets the post HIDDEN in the same transaction.")
q("Q-COM-006", "Moderation queue (open reports and held posts)", "SVC-11", "UC-COM-07; API-11-015",
  """(SELECT 'report' AS kind, target_type::text, target_id, created_at FROM reports WHERE status = 'OPEN' ORDER BY created_at LIMIT 50)
 UNION ALL
 (SELECT 'held', 'POST', id, created_at FROM posts WHERE status = 'HELD' ORDER BY created_at LIMIT 50)
 ORDER BY created_at LIMIT 50""", [], ["ix_reports_queue", "ix_posts_held"])
q("Q-COM-007", "Upheld violations of an author in 90 days (sanction ladder)", "SVC-11", "BR-COM-006",
  """SELECT count(*) FROM moderation_actions
 WHERE author_id = $1::uuid AND created_at > now() - interval '90 days' AND action IN ('HIDE', 'WARN', 'SUSPEND_24H', 'SUSPEND_7D')""",
  ["(SELECT author_id FROM moderation_actions LIMIT 1)"], ["ix_moderation_actions_author_recent"])
q("Q-COM-008", "Verify an answer (lock post, check limit and author)", "SVC-11", "BR-COM-004; UC-COM-05",
  ["SELECT verified_count FROM posts WHERE id = $1::uuid FOR UPDATE",
   """UPDATE comments SET verified_by = $2::uuid, verified_at = now() WHERE id = $3::uuid AND post_id = $1::uuid
 AND author_id <> $2::uuid AND verified_by IS NULL RETURNING id"""],
  [["(SELECT post_id FROM comments OFFSET 4 LIMIT 1)"], ["(SELECT post_id FROM comments OFFSET 4 LIMIT 1)", "gen_random_uuid()", "(SELECT id FROM comments OFFSET 4 LIMIT 1)"]],
  ["pk_posts", "pk_comments"], kind="write",
  notes="The service increments posts.verified_count only if fewer than 3 and the UPDATE returned a row.")

# ============================== dealer (DLR)
q("Q-DLR-001", "Radius search with ranking", "SVC-12", "FR-DLR-003, 004; BR-DLR-001, 002",
  """WITH o AS (SELECT ST_MakePoint($1::float8, $2::float8)::geography AS g)
 SELECT d.id, d.shop_name, ST_Distance(d.location, o.g) / 1000 AS km,
        0.5 * (1 - ST_Distance(d.location, o.g) / ($3::int * 1000.0)) + 0.3 * (d.bayes_rating / 5)
        + 0.2 * (coalesce(d.verification_expires_at >= current_date, false))::int AS score
 FROM dealers d, o
 WHERE d.status = 'ACTIVE' AND ST_DWithin(d.location, o.g, $3::int * 1000)
   AND ($4::dealer_category IS NULL OR EXISTS (SELECT 1 FROM dealer_categories c WHERE c.dealer_id = d.id AND c.category = $4::dealer_category))
 ORDER BY score DESC, km LIMIT 50""", ["77.10", "13.34", "10", "'SEED'"], ["ix_dealers_location"], spatial=True)
q("Q-DLR-002", "Search origin from district when location is not shared", "SVC-12", "BR-DLR-001",
  "SELECT centroid FROM district_centroids WHERE district_code = $1::varchar", ["'D4'"], [], notes="30-row reference table; sequential scan expected.")
q("Q-DLR-003", "Insert review and update Bayesian rating (one transaction)", "SVC-12", "BR-DLR-002, 003; UC-DLR-03",
  ["INSERT INTO reviews (id, dealer_id, farmer_id, rating, text) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3::smallint, $4::varchar)",
   """UPDATE dealers SET rating_sum = rating_sum + $2::int, rating_count = rating_count + 1,
       bayes_rating = round((5 * 3.5 + rating_sum + $2::int) / (5 + rating_count + 1.0), 2)
 WHERE id = $1::uuid RETURNING bayes_rating"""],
  [["(SELECT id FROM dealers OFFSET 3 LIMIT 1)", "gen_random_uuid()", "4", "'Good seed'"], ["(SELECT id FROM dealers OFFSET 3 LIMIT 1)", "4"]],
  ["pk_dealers"], kind="write", notes="uq_reviews_1 enforces one review per farmer; the eligibility gRPC check (HasDealerReplied) runs before.")
q("Q-DLR-004", "Reviews of a dealer, newest first", "SVC-12", "FR-DLR-006; API-12-006",
  "SELECT id, rating, text, created_at FROM reviews WHERE dealer_id = $1::uuid ORDER BY created_at DESC LIMIT 20",
  ["(SELECT id FROM dealers OFFSET 3 LIMIT 1)"], ["ix_reviews_dealer_recent"])

# ============================== messaging / notification (MSG)
CV = "(SELECT id FROM conversations OFFSET 12 LIMIT 1)"
SND = "(SELECT created_by FROM conversations OFFSET 12 LIMIT 1)"
q("Q-MSG-001", "Get or create a direct conversation", "SVC-13", "FR-MSG-001; UC-MSG-01",
  ["""INSERT INTO conversations (id, kind, direct_key, created_by) VALUES (gen_random_uuid(), 'DIRECT', $1::varchar, $2::uuid)
 ON CONFLICT (direct_key) DO NOTHING RETURNING id""", "SELECT id FROM conversations WHERE direct_key = $1::varchar"],
  [["'a1:b2'", "gen_random_uuid()"], ["'u12:v12'"]], ["uq_conversations_direct_key"], kind="write",
  notes="direct_key = smaller user id + ':' + larger user id. When the INSERT returns nothing, the SELECT returns the existing row.")
q("Q-MSG-002", "Idempotent send: return existing message for a retried client_message_id", "SVC-13", "FR-MSG-006; SD-07",
  "SELECT id, seq FROM messages WHERE conversation_id = $1::uuid AND sender_id = $2::uuid AND client_message_id = $3::uuid",
  [CV, SND, "(SELECT client_message_id FROM messages LIMIT 1)"], ["uq_messages_2"])
q("Q-MSG-003", "Assign next sequence and store a message", "SVC-13", "FR-MSG-003, 006; BR-MSG-005",
  """WITH c AS (UPDATE conversations SET last_seq = last_seq + 1, last_message_at = now() WHERE id = $1::uuid RETURNING last_seq),
      m AS (INSERT INTO messages (id, conversation_id, seq, sender_id, client_message_id, type, text)
            SELECT gen_random_uuid(), $1::uuid, c.last_seq, $2::uuid, $3::uuid, 'TEXT', $4::varchar FROM c
            ON CONFLICT (conversation_id, sender_id, client_message_id) DO NOTHING RETURNING id, seq),
      s AS (UPDATE participants SET last_read_seq = greatest(last_read_seq, (SELECT seq FROM m)),
                                    last_delivered_seq = greatest(last_delivered_seq, (SELECT seq FROM m))
            WHERE conversation_id = $1::uuid AND user_id = $2::uuid AND EXISTS (SELECT 1 FROM m))
 SELECT id, seq FROM m""", [CV, SND, "gen_random_uuid()", "'Leaves have brown spots'"], ["pk_conversations"], kind="write",
  notes="The conversation row lock serialises senders per conversation. A conflicting retry leaves a gap in seq (allowed); the client then runs Q-MSG-002. The sender's own watermarks advance so own messages never count as unread. The outbox row is written in the same transaction.")
q("Q-MSG-004", "History page before a sequence", "SVC-13", "FR-MSG-008; API-13-005",
  "SELECT id, seq, sender_id, type, text, status, sent_at FROM messages WHERE conversation_id = $1::uuid AND seq < $2::bigint ORDER BY seq DESC LIMIT 50",
  [CV, "80"], ["uq_messages_1"])
q("Q-MSG-005", "Resume: messages after the client's last seen sequence", "SVC-13", "FR-MSG-004; SD-07",
  "SELECT id, seq, sender_id, type, text, sent_at FROM messages WHERE conversation_id = $1::uuid AND seq > $2::bigint ORDER BY seq LIMIT 500",
  [CV, "95"], ["uq_messages_1"])
q("Q-MSG-006", "Conversation list with unread counts", "SVC-13", "FR-MSG-007; API-13-001",
  """SELECT c.id, c.kind, c.title, c.last_message_at, c.last_seq - p.last_read_seq AS unread
 FROM participants p JOIN conversations c ON c.id = p.conversation_id
 WHERE p.user_id = $1::uuid AND p.left_at IS NULL ORDER BY c.last_message_at DESC NULLS LAST LIMIT 30""",
  ["(SELECT user_id FROM participants OFFSET 20 LIMIT 1)"], ["ix_participants_user"])
q("Q-MSG-007", "Advance read and delivered watermarks (forward only)", "SVC-13", "BR-MSG-005; FR-MSG-005",
  """UPDATE participants SET last_read_seq = greatest(last_read_seq, $3::bigint), last_delivered_seq = greatest(last_delivered_seq, $3::bigint)
 WHERE conversation_id = $1::uuid AND user_id = $2::uuid RETURNING last_delivered_seq, last_read_seq""",
  [CV, "(SELECT user_id FROM participants WHERE conversation_id = " + CV + " LIMIT 1)", "99"], ["pk_participants"], kind="write")
q("Q-MSG-008", "Permission inputs: roles, status and blocks from local replica", "SVC-13", "BR-MSG-001, 006; ADR-015",
  """SELECT u.user_id, u.roles, u.status,
        EXISTS (SELECT 1 FROM blocks b WHERE b.blocker_id = $2::uuid AND b.blocked_id = $1::uuid) AS blocked
 FROM user_directory u WHERE u.user_id IN ($1::uuid, $2::uuid)""",
  ["(SELECT user_id FROM user_directory OFFSET 1 LIMIT 1)", "(SELECT user_id FROM user_directory OFFSET 2 LIMIT 1)"], ["pk_user_directory"],
  notes="The blocks probe uses pk_blocks at scale; with ~40 local rows a scan is chosen.")
q("Q-MSG-009", "HasDealerReplied (review eligibility)", "SVC-13", "BR-DLR-003; SD-08",
  """SELECT EXISTS (SELECT 1 FROM conversations c JOIN messages m ON m.conversation_id = c.id
                WHERE c.direct_key = $1::varchar AND m.sender_id = $2::uuid) AS replied""",
  ["'u12:v12'", "gen_random_uuid()"], ["uq_conversations_direct_key"])
q("Q-MSG-010", "Collapse a message notification per conversation", "SVC-14", "BR-MSG-007",
  """INSERT INTO notifications (id, user_id, type, title, body, link, collapse_key, source_event_id)
 VALUES (gen_random_uuid(), $1::uuid, 'MESSAGE', 'New message', $2::varchar, $3::varchar, $4::varchar, gen_random_uuid())
 ON CONFLICT (user_id, collapse_key) WHERE read_at IS NULL AND collapse_key IS NOT NULL
 DO UPDATE SET count = notifications.count + 1, body = EXCLUDED.body, updated_at = now() RETURNING count""",
  ["gen_random_uuid()", "'Leaves have brown spots'", "'/conversations/x'", "'conv-123'"], ["uq_notifications_1"], kind="write")
q("Q-MSG-011", "Unread notification count", "SVC-14", "FR-MSG-015; API-14-004",
  "SELECT count(*) FROM notifications WHERE user_id = $1::uuid AND read_at IS NULL",
  ["(SELECT user_id FROM notifications OFFSET 8 LIMIT 1)"], ["ix_notifications_unread"])
q("Q-MSG-012", "Notification centre page", "SVC-14", "FR-MSG-013; API-14-001",
  "SELECT id, type, title, body, link, count, read_at, created_at FROM notifications WHERE user_id = $1::uuid ORDER BY created_at DESC LIMIT 30",
  ["(SELECT user_id FROM notifications OFFSET 8 LIMIT 1)"], ["ix_notifications_user_recent"])

q("Q-MSG-013", "Median first-reply time of an expert over 30 days", "SVC-13", "BR-MSG-008; UC-DIS-03",
  """SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY reply - asked) AS median_first_reply
 FROM (SELECT (SELECT min(m.sent_at) FROM messages m WHERE m.conversation_id = p.conversation_id
               AND m.sender_id <> $1::uuid AND m.sent_at > now() - interval '30 days') AS asked,
              (SELECT min(r.sent_at) FROM messages r WHERE r.conversation_id = p.conversation_id
               AND r.sender_id = $1::uuid AND r.sent_at > now() - interval '30 days') AS reply
       FROM participants p WHERE p.user_id = $1::uuid AND p.left_at IS NULL) t
 WHERE reply > asked""", ["(SELECT user_id FROM participants OFFSET 20 LIMIT 1)"], ["ix_participants_user", "uq_messages_1|ix_messages_sender"],
  notes="Computed nightly for every verified expert and stored on the expert's user_directory entry for ranking; never on the request path.")

# ============================== platform (PLT)
q("Q-PLT-001", "Outbox relay: claim a batch of pending events", "SVC-13", "ADR-005; NFR-PLT-REL-005",
  "SELECT id, event_type, partition_key, payload FROM outbox_events WHERE status = 'PENDING' ORDER BY seq LIMIT 100 FOR UPDATE SKIP LOCKED",
  [], ["ix_outbox_events_pending"], kind="write",
  notes="Same in every service database. Run only by the relay holding the database's advisory lock (AGN-DOC-18). Ordered by seq, assigned at insert, because created_at is the transaction start time and misorders lock-waiting transactions. After Kafka acknowledges, the relay sets status = PUBLISHED, published_at = now() for the claimed ids.")
q("Q-PLT-002", "Idempotent consumer: record the event before applying its effect", "SVC-14", "ADR-005; NFR-PLT-REL-001",
  """INSERT INTO processed_events (event_id, event_type, status, attempts, processed_at)
 VALUES ($1::uuid, $2::varchar, 'PROCESSED', 1, now()) ON CONFLICT (event_id) DO NOTHING RETURNING event_id""",
  ["gen_random_uuid()", "'market.alert.triggered.v1'"], ["pk_processed_events"], kind="write",
  notes="No row returned means a duplicate delivery: the consumer skips the effect. Both run in one transaction.")
q("Q-PLT-003", "Media ownership check before issuing a signed URL", "SVC-15", "API-15-003",
  "SELECT bucket, object_key, content_type FROM media_objects WHERE id = $1::uuid AND owner_id = $2::uuid AND deleted_at IS NULL",
  ["(SELECT id FROM media_objects OFFSET 3 LIMIT 1)", "(SELECT owner_id FROM media_objects OFFSET 3 LIMIT 1)"], ["pk_media_objects|ix_media_objects_owner"])

QIDS = {x["id"] for x in Q}
assert len(QIDS) == len(Q)
