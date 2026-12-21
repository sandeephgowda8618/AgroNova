"""Synthetic seed data for validating AGN-DOC-10 queries (volumes sized so the planner prefers indexes).
Run after validate_ddl.py. Not product data."""
import subprocess, sys
PSQL = ["psql", "-h", "/tmp", "-p", "5499", "-U", "postgres", "-v", "ON_ERROR_STOP=1", "-q"]

SEED = {
"agn_identity": """
INSERT INTO users (id, mobile_e164, email, display_name, status)
SELECT gen_random_uuid(), '+9190000' || lpad(g::text, 5, '0'), 'user' || g || '@example.in', 'User ' || g, 'ACTIVE'
FROM generate_series(1, 20000) g;
INSERT INTO refresh_tokens (id, user_id, family_id, token_hash, expires_at)
SELECT gen_random_uuid(), u.id, gen_random_uuid(), sha256((u.id::text || k)::bytea), now() + interval '30 days'
FROM users u, generate_series(1, 3) k;
INSERT INTO role_assignments (id, user_id, role) SELECT gen_random_uuid(), id, 'FARMER' FROM users;
INSERT INTO verification_applications (id, user_id, role_requested, status, evidence)
SELECT gen_random_uuid(), id, 'DEALER', CASE WHEN random() < 0.05 THEN 'PENDING' ELSE 'APPROVED' END::verification_application, '{}'
FROM users WHERE random() < 0.2;
INSERT INTO audit_log (id, actor_id, actor_role, action, target_type, target_id, outcome, source_service, occurred_at)
SELECT gen_random_uuid(), (SELECT id FROM users OFFSET (g % 20000) LIMIT 1), 'FARMER', 'login', 'user', g::text, 'success', 'identity-service',
       now() - (g || ' minutes')::interval
FROM generate_series(1, 30000) g;
""",
"agn_profile": """
INSERT INTO districts (code, state_code, names, centroid) SELECT 'D' || g, 'KA', '{}', '\\x00' FROM generate_series(1, 30) g;
INSERT INTO crops (code, names, in_disease_scope, in_market_scope) VALUES
 ('tomato','{}',true,true),('potato','{}',true,true),('onion','{}',false,true),('maize','{}',true,true),('rice','{}',true,true),('wheat','{}',true,true);
INSERT INTO profiles (user_id, display_name, district_code, roles)
SELECT gen_random_uuid(), 'P' || g, 'D' || (g % 30 + 1), CASE WHEN g % 40 = 0 THEN '{FARMER,EXPERT}' ELSE '{FARMER}' END::user_role[]
FROM generate_series(1, 20000) g;
INSERT INTO expert_expertise SELECT user_id, (ARRAY['tomato','potato','onion','maize','rice','wheat'])[1 + (abs(hashtext(user_id::text)) % 6)]
FROM profiles WHERE 'EXPERT' = ANY(roles);
INSERT INTO profile_crops SELECT user_id, 'tomato' FROM profiles;
""",
"agn_assistant": """
INSERT INTO sessions (id, user_id, language, last_active_at)
SELECT gen_random_uuid(), gen_random_uuid(), 'KN', now() - (g % 300 || ' days')::interval FROM generate_series(1, 10000) g;
INSERT INTO turns (id, session_id, seq, input_mode, question_text, question_language, answer_text, outcome)
SELECT gen_random_uuid(), s.id, k, 'TEXT', 'q', 'KN', 'a', 'ANSWERED' FROM sessions s, generate_series(1, 5) k;
INSERT INTO ratings (turn_id, user_id, helpful) SELECT id, gen_random_uuid(), random() > 0.1 FROM turns WHERE random() < 0.3;
""",
"agn_knowledge": """
INSERT INTO index_versions (id, embedding_model, embedding_dim, reranker_model, status) VALUES
 ('00000000-0000-0000-0000-00000000a001', 'bge-m3@rev', 1024, 'bge-reranker@rev', 'ACTIVE');
INSERT INTO documents (id, title, publisher, language, crop_codes, disease_codes, publication_date, licence, media_id, status)
SELECT gen_random_uuid(), 'Doc ' || g, 'ICAR', 'EN', ARRAY['tomato'], ARRAY[CASE WHEN g % 10 = 0 THEN 'tomato.late_blight' ELSE 'tomato.early_blight' END],
       '2022-01-01', 'CC-BY', gen_random_uuid(), 'INDEXED'
FROM generate_series(1, 200) g;
INSERT INTO chunks (id, document_id, index_version_id, seq, language, text, embedding, token_count)
SELECT gen_random_uuid(), d.id, '00000000-0000-0000-0000-00000000a001', k, 'EN',
       CASE WHEN k = 25 AND d.title LIKE '%0' THEN 'late blight tomato fungicide spray ' ELSE 'drip irrigation schedule soil moisture ' END || md5(d.id::text || k),
       (SELECT array_agg(random() + g * 0)::vector FROM generate_series(1, 1024) g WHERE d.id IS NOT NULL AND k > 0), 200
FROM documents d, generate_series(1, 25) k;
""",
"agn_disease": """
INSERT INTO disease_classes (code, crop_code, names, is_healthy) VALUES ('tomato.late_blight','tomato','{}',false),('tomato.healthy','tomato','{}',true);
INSERT INTO model_versions (id, model_name, version, status, mlflow_run_id, metrics, thresholds, licence, checksum) VALUES
 (gen_random_uuid(),'leaf-classifier','1.1.0','ACTIVE','r1','{}','{}','Apache-2.0','x'),
 (gen_random_uuid(),'leaf-classifier','1.2.0','CANDIDATE','r2','{}','{}','Apache-2.0','y');
INSERT INTO diagnoses (id, user_id, media_id, status, top_class_code, top_probability, created_at)
SELECT gen_random_uuid(), (ARRAY(SELECT gen_random_uuid() FROM generate_series(1, 2000)))[1 + g % 2000], gen_random_uuid(),
       CASE WHEN g % 500 = 0 THEN 'QUEUED' ELSE 'DIAGNOSED' END::diagnosis, 'tomato.late_blight', 0.9, now() - (g || ' minutes')::interval
FROM generate_series(1, 50000) g;
INSERT INTO labels (id, diagnosis_id, labeller_id, labeller_role, class_code)
SELECT gen_random_uuid(), id, gen_random_uuid(), 'EXPERT', 'tomato.late_blight' FROM diagnoses WHERE random() < 0.02;
INSERT INTO training_consents SELECT DISTINCT user_id, true FROM diagnoses;
""",
"agn_market_data": """
DO $$ BEGIN FOR y IN 2001..2027 LOOP
  EXECUTE format('CREATE TABLE price_observations_%s PARTITION OF price_observations FOR VALUES FROM (%L) TO (%L)', y, y || '-01-01', (y + 1) || '-01-01');
END LOOP; END $$;
INSERT INTO ingestion_runs (id, kind, source, status, range_from, range_to) VALUES ('00000000-0000-0000-0000-00000000b001','BACKFILL','ARCHIVE','SUCCEEDED','2001-01-01','2026-12-19');
INSERT INTO commodities VALUES (78,'tomato','Tomato',now()),(23,'onion','Onion',now()),(24,'potato','Potato',now()),(4,'maize','Maize',now()),(2,'rice','Paddy(Common)',now()),(1,'wheat','Wheat',now());
INSERT INTO markets (id, code, name, in_scope, location) SELECT g, 'KA-m' || g, 'Market ' || g, g <= 48, '\\x00' FROM generate_series(1, 60) g;
INSERT INTO price_observations (trade_date, market_id, commodity_id, variety, grade, min_price, max_price, modal_price, arrivals_tonnes, source, run_id)
SELECT d::date, m, c, 'Local', 'FAQ', 1000 + (random() * 500)::int, 2600, 1800, (random() * 50)::numeric(12,3), 'ARCHIVE', '00000000-0000-0000-0000-00000000b001'
FROM generate_series('2012-01-01'::date, '2026-12-19'::date, '1 day') d,
     (SELECT g AS m FROM generate_series(1, 8) g) mm, (VALUES (78),(23),(24),(4),(2),(1)) cc(c)
WHERE extract(dow FROM d) <> 0;
INSERT INTO series (id, commodity_id, market_id, measure, last_date, is_stale)
SELECT cr.crop_code || ':KA-m' || m || ':' || lower(me::text), cr.id, m, me, '2026-12-19', false
FROM commodities cr, generate_series(1, 8) m, unnest(enum_range(NULL::series_measure)) me;
INSERT INTO alerts (id, user_id, series_id, direction, threshold, status, expires_at)
SELECT gen_random_uuid(), gen_random_uuid(), s.id, CASE WHEN k % 2 = 0 THEN 'ABOVE' ELSE 'BELOW' END::alert_direction, 1500 + k * 10,
       CASE WHEN k % 7 = 0 THEN 'EXPIRED' ELSE 'ARMED' END::price_alert, now() + interval '60 days'
FROM series s, generate_series(1, 60) k WHERE s.measure = 'MODAL';
INSERT INTO forecasts_read (series_id, granularity, model, model_version, trained_at, mase, baseline, horizon, source_event_id)
SELECT id, 'WEEKLY', 'sarima', '1.0.0', now(), 0.8, false, '[]', gen_random_uuid() FROM series WHERE measure = 'MODAL';
INSERT INTO quarantine (id, run_id, raw, failed_check) SELECT gen_random_uuid(), '00000000-0000-0000-0000-00000000b001', '{}', 'outlier_band' FROM generate_series(1, 500);
""",
"agn_forecasting": """
INSERT INTO training_runs (id, trigger, status) VALUES ('00000000-0000-0000-0000-00000000c001','SCHEDULE','SUCCEEDED');
INSERT INTO series_registry (series_id, kind, classification, history_weeks, classified_at)
SELECT 'tomato:KA-m' || g || ':modal', 'PRICE', 'REGULAR', 700, now() FROM generate_series(1, 48) g;
INSERT INTO model_selections (id, run_id, series_id, granularity, chosen_model, mase, baseline, report)
SELECT gen_random_uuid(), '00000000-0000-0000-0000-00000000c001', series_id, 'WEEKLY', 'sarima', 0.8, false, '{}' FROM series_registry;
INSERT INTO forecasts (id, series_id, granularity, selection_id, status, model_version, mlflow_run_id, horizon, is_current)
SELECT gen_random_uuid(), series_id, granularity, id, 'PUBLISHED', '1.0.0', 'r', '[]', true FROM model_selections;
INSERT INTO demand_signals SELECT 'D' || (g % 30), (ARRAY['SEED','FERTILISER','PESTICIDE','EQUIPMENT'])[1 + g % 4]::dealer_category,
       date_trunc('week', now())::date - (g / 120) * 7, (random() * 3)::int FROM generate_series(1, 12000) g ON CONFLICT DO NOTHING;
""",
"agn_community": """
INSERT INTO posts (id, author_id, title, body, language, crop_codes, status, score, comment_count, created_at)
SELECT gen_random_uuid(), gen_random_uuid(), 'Leaf spots on tomato ' || g, CASE WHEN g % 20 = 0 THEN 'brown spots yellow leaves blight question ' ELSE 'market price storage advice ' END || md5(g::text), 'EN',
       ARRAY[(ARRAY['tomato','potato','onion','maize','rice','wheat'])[1 + g % 6]],
       CASE WHEN g % 200 = 0 THEN 'HELD' ELSE 'PUBLISHED' END::community_content, (random() * 50)::int, g % 5, now() - (g || ' minutes')::interval
FROM generate_series(1, 30000) g;
INSERT INTO comments (id, post_id, author_id, body, status)
SELECT gen_random_uuid(), p.id, gen_random_uuid(), 'answer', 'PUBLISHED' FROM posts p, generate_series(1, 3) k;
INSERT INTO votes (user_id, target_type, target_id, value) SELECT gen_random_uuid(), 'POST', id, 1 FROM posts;
INSERT INTO reports (id, reporter_id, target_type, target_id, reason, status)
SELECT gen_random_uuid(), gen_random_uuid(), 'POST', id, 'spam', CASE WHEN random() < 0.2 THEN 'OPEN' ELSE 'DISMISSED' END::report_status
FROM posts WHERE random() < 0.05;
INSERT INTO moderation_actions (id, moderator_id, target_type, target_id, author_id, action, reason)
SELECT gen_random_uuid(), gen_random_uuid(), 'POST', id, author_id, 'WARN', 'spam' FROM posts WHERE random() < 0.02;
""",
"agn_dealer": """
INSERT INTO district_centroids SELECT 'D' || g, '\\x00' FROM generate_series(1, 30) g;
INSERT INTO dealers (id, user_id, shop_name, address, district_code, location, licence_numbers, verification_expires_at, status)
SELECT gen_random_uuid(), gen_random_uuid(), 'Shop ' || g, 'Addr', 'D' || (g % 30 + 1), '\\x00', '{}', current_date + 200, 'ACTIVE'
FROM generate_series(1, 10000) g;
INSERT INTO dealer_categories SELECT id, 'SEED' FROM dealers;
INSERT INTO reviews (id, dealer_id, farmer_id, rating) SELECT gen_random_uuid(), d.id, gen_random_uuid(), 1 + k FROM dealers d, generate_series(0, 3) k;
""",
"agn_messaging": """
INSERT INTO conversations (id, kind, direct_key, created_by, last_seq, last_message_at)
SELECT gen_random_uuid(), 'DIRECT', 'u' || g || ':v' || g, gen_random_uuid(), 100, now() - (g || ' minutes')::interval FROM generate_series(1, 2000) g;
INSERT INTO participants (conversation_id, user_id, role, last_delivered_seq, last_read_seq)
SELECT c.id, gen_random_uuid(), 'MEMBER', 100, 90 FROM conversations c, generate_series(1, 2);
INSERT INTO messages (id, conversation_id, seq, sender_id, client_message_id, type, text, sent_at)
SELECT gen_random_uuid(), c.id, k, c.created_by, gen_random_uuid(), 'TEXT', 'hello', now() - ((100 - k) || ' minutes')::interval
FROM conversations c, generate_series(1, 100) k;
INSERT INTO user_directory (user_id, roles, status, language, source_event_time) SELECT user_id, '{FARMER}', 'ACTIVE', 'KN', now() FROM participants;
INSERT INTO blocks SELECT user_id, gen_random_uuid() FROM participants WHERE random() < 0.01;
""",
"agn_notification": """
INSERT INTO notifications (id, user_id, type, title, body, link, source_event_id, read_at, created_at)
SELECT gen_random_uuid(), (ARRAY(SELECT gen_random_uuid() FROM generate_series(1, 5000)))[1 + g % 5000], 'REPLY', 't', 'b', '/x', gen_random_uuid(),
       CASE WHEN g % 4 = 0 THEN NULL ELSE now() END, now() - (g || ' seconds')::interval
FROM generate_series(1, 200000) g;
""",
"agn_media": """
INSERT INTO upload_sessions (id, owner_id, purpose, content_type, declared_size, object_key, status, expires_at)
SELECT gen_random_uuid(), gen_random_uuid(), 'DIAGNOSIS_IMAGE', 'image/jpeg', 100000, 'k' || g, 'COMPLETED', now() FROM generate_series(1, 20000) g;
INSERT INTO media_objects (id, owner_id, purpose, upload_id, bucket, object_key, content_type, size_bytes, sha256)
SELECT gen_random_uuid(), owner_id, purpose, id, 'diagnosis-images', object_key, content_type, declared_size, md5(object_key) FROM upload_sessions;
""",
}
# outbox / processed events in every database
STD = """
INSERT INTO outbox_events (id, event_type, partition_key, payload, status, published_at)
SELECT gen_random_uuid(), 'x.y.z.v1', 'k', '{}', CASE WHEN g % 100 = 0 THEN 'PENDING' ELSE 'PUBLISHED' END::outbox_record,
       CASE WHEN g % 100 = 0 THEN NULL ELSE now() END FROM generate_series(1, 20000) g;
INSERT INTO processed_events (event_id, event_type, status, processed_at) SELECT gen_random_uuid(), 'x.y.z.v1', 'PROCESSED', now() FROM generate_series(1, 20000);
"""
if __name__ == "__main__":
    bad = 0
    for db, sql in SEED.items():
        r = subprocess.run(PSQL + ["-d", db], input=sql + STD + "\nVACUUM ANALYZE;", capture_output=True, text=True)
        print(("OK  " if r.returncode == 0 else "FAIL") + f" {db} {r.stderr.strip()[:300]}")
        bad += r.returncode != 0
    sys.exit(1 if bad else 0)
