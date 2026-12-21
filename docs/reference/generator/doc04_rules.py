import sys
from agn_style import *
from registry import BR

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused.pdf"
doc = AGNDoc(OUT, "AGN-DOC-04", "Business Rules Catalogue", "1.3", "20 December 2026", "Baseline")

SVC = {"01": "api-gateway", "02": "identity-service", "03": "profile-service", "04": "assistant-service",
       "05": "knowledge-service", "06": "llm-inference-service", "07": "speech-language-service",
       "08": "disease-service", "09": "market-data-service", "10": "forecasting-service",
       "11": "community-service", "12": "dealer-service", "13": "messaging-service",
       "14": "notification-service", "15": "media-service"}


def s(*ids): return ", ".join(f"SVC-{i} {SVC[i]}" for i in ids)


# Each rule: id, type, statement, params [(key, value)], rationale, enforced, traces, violation (code, http, behaviour)
R = [
# ---------------- IDN
("BR-IDN-001", "Constraint", "A mobile number (normalised to E.164) and an email address (lower-cased) can each belong to only one account, including suspended accounts. Deleted accounts release their identifiers after the deletion period of BR-IDN-007.",
 [("idn.identifier.unique", "mobile, email")], "Prevents duplicate identities and review or vote manipulation.", s("02"),
 "FR-IDN-001; UC-IDN-01", ("IDN_DUPLICATE_ACCOUNT", "409", "Registration refused; offer login or reset")),
("BR-IDN-002", "Constraint", "Passwords have at least 10 characters with at least one letter and one digit, must not appear in the bundled list of 10,000 most common breached passwords, and must not contain the user's mobile number or email.",
 [("idn.password.min_length", "10"), ("idn.password.blocklist_size", "10,000")], "Balances security with low-literacy users who cannot manage complex rules.", s("02"),
 "FR-IDN-001, FR-IDN-007; UC-IDN-01, UC-IDN-06", ("IDN_WEAK_PASSWORD", "422", "Show the specific failed condition")),
("BR-IDN-003", "Timing", "Access tokens live 15 minutes. Refresh tokens live 30 days, are single-use and rotate on every refresh. Re-use of a rotated refresh token revokes the whole token family. A user may hold at most 5 active sessions; a sixth login revokes the oldest.",
 [("idn.token.access_ttl", "15 min"), ("idn.token.refresh_ttl", "30 days"), ("idn.session.max_active", "5")], "Limits the damage of a stolen token while keeping farmers logged in on their phone.", s("02", "01"),
 "FR-IDN-002, NFR-PLT-SEC-001; UC-IDN-02", ("IDN_TOKEN_EXPIRED / IDN_TOKEN_REUSED", "401", "Client refreshes, or forces re-login on reuse")),
("BR-IDN-004", "Timing", "A password-reset token is valid for 30 minutes, can be used once, and is invalidated when a newer token is issued. At most 3 reset requests per account per hour. The response to a reset request is identical whether or not the account exists.",
 [("idn.reset.ttl", "30 min"), ("idn.reset.max_per_hour", "3")], "Prevents account takeover and account enumeration.", s("02"),
 "FR-IDN-007; UC-IDN-06", ("IDN_RESET_TOKEN_INVALID", "400", "Offer to send a new token")),
("BR-IDN-005", "Constraint", "Expert applicants provide an agricultural qualification (B.Sc. Agriculture or equivalent) or proof of employment at a KVK, ICAR institute, state agricultural university or state agriculture/horticulture department, plus identity proof. Dealer applicants provide the state-issued licence number for each category they sell (seed, fertiliser, pesticide) and the shop address. Up to 3 documents, PDF/JPEG/PNG, 5 MB each. A rejected applicant may re-apply after 7 days.",
 [("idn.verify.max_docs", "3"), ("idn.verify.max_doc_size", "5 MB"), ("idn.verify.reapply_after", "7 days")], "Expert and dealer badges are trust signals; they must rest on checkable evidence.", s("02", "15"),
 "FR-IDN-003, FR-DLR-002; UC-IDN-04, UC-IDN-05", ("IDN_EVIDENCE_INVALID", "422", "Application not created")),
("BR-IDN-006", "Constraint", "Five consecutive failed logins for an account within 15 minutes lock it for 15 minutes. Independently, 20 failed logins from one IP address within 15 minutes block that IP for 15 minutes. A successful login resets the account counter.",
 [("idn.lockout.account_attempts", "5 / 15 min"), ("idn.lockout.ip_attempts", "20 / 15 min"), ("idn.lockout.duration", "15 min")], "Stops password guessing without permanent lockouts.", s("02", "01"),
 "UC-IDN-02, NFR-PLT-SEC-004", ("IDN_ACCOUNT_LOCKED", "423", "Show time until unlock")),
("BR-IDN-007", "Timing", "Account deletion requires password confirmation. Within 7 days: credentials, profile, location, diagnosis images, voice audio and reviews are deleted. Posts, comments and messages remain, attributed to \u201cDeleted user\u201d. Audit entries are kept for 1 year with a pseudonymous user ID.",
 [("idn.delete.completion", "7 days"), ("plt.audit.retention", "1 year")], "Honours the right to leave while keeping conversations and threads coherent for others.", "All services (consume user-deleted event)",
 "FR-IDN-008; UC-IDN-08", ("IDN_CONFIRMATION_FAILED", "403", "Deletion refused")),
# ---------------- AST
("BR-AST-001", "Computation", "The assistant generates an answer only when at least one retrieved passage has a reranker relevance score at or above the threshold. Otherwise it returns the no-reliable-answer response with an Ask-an-expert option. The initial threshold is 0.35; the tuned value is fixed in AGN-DOC-14 and any change is recorded as an ADR.",
 [("ast.retrieval.min_relevance", "0.35 (initial)"), ("ast.retrieval.top_k", "5 after rerank")], "Prevents fluent answers without evidence (AP-05 Honest AI).", s("04", "05"),
 "FR-AST-004; UC-AST-01", ("—", "200", "Fallback response, not an error")),
("BR-AST-002", "Constraint", "Every factual sentence in an answer must be supported by at least one retrieved passage. Each citation shows document title, publisher and section or page. At most 5 citations per answer. Unsupported sentences are removed; the answer is regenerated at most once; if still unsupported, BR-AST-001 fallback applies.",
 [("ast.citation.max", "5"), ("ast.regenerate.max", "1")], "Makes answers checkable by farmers and experts.", s("04"),
 "FR-AST-003; UC-AST-01; NFR-AST-AIQ-003", ("—", "200", "Unsupported content removed or fallback")),
("BR-AST-003", "Constraint", "The assistant never recommends a pesticide that is banned or restricted in India according to the safety list held in the corpus (each entry with source and effective date), never states a dose above the product label, and adds a protective-equipment note whenever it recommends chemical control. Matching requests receive the safety response with a citation.",
 [("ast.safety.list_source", "Corpus document, admin-maintained")], "Wrong pesticide advice can poison people and crops.", s("04", "05"),
 "FR-AST-007; UC-AST-01", ("—", "200", "Safety response")),
("BR-AST-004", "Timing", "Session context sent to the model is the last 10 turns or 3,000 tokens, whichever is smaller. Sessions are kept 180 days, then deleted. A user can delete a session at any time.",
 [("ast.context.max_turns", "10"), ("ast.context.max_tokens", "3,000"), ("ast.session.retention", "180 days")], "Fits the small model's context window and limits data retention.", s("04"),
 "FR-AST-005; UC-AST-01", ("—", "—", "Older turns dropped silently")),
("BR-AST-005", "Constraint", "A document enters the corpus only if: its publisher is on the approved list (Ministry of Agriculture and Farmers Welfare, ICAR and its institutes, state agricultural universities, KVKs, state agriculture and horticulture departments); its licence permits this use; publication date, language and crops are recorded. Documents older than 10 years are flagged for review. Retired documents are excluded from retrieval. Expert corrections need Administrator approval.",
 [("ast.corpus.review_age", "10 years")], "Grounding is only as good as the sources.", s("05"),
 "FR-AST-011, FR-AST-012; UC-AST-05, UC-AST-06", ("AST_DOCUMENT_REJECTED", "422", "Upload refused with reason")),
("BR-AST-006", "Constraint", "A user may send at most 30 assistant requests per hour and 200 per day; voice and text count equally. Applied in addition to BR-PLT-001.",
 [("ast.rate.per_hour", "30"), ("ast.rate.per_day", "200")], "Protects the single local LLM from overload.", s("01", "04"),
 "UC-AST-01", ("AST_RATE_LIMITED", "429", "Ask the user to wait; Retry-After header")),
# ---------------- DIS
("BR-DIS-001", "Constraint", "Diagnosis images are JPEG or PNG, at most 10 MB as uploaded. The client resizes to at most 1,600 px on the longest side before upload. One image per diagnosis. EXIF metadata, including location, is stripped on storage.",
 [("dis.image.max_size", "10 MB"), ("dis.image.client_max_px", "1,600"), ("dis.image.formats", "JPEG, PNG")], "Keeps uploads fast on mobile data and protects location privacy.", s("08", "15"),
 "FR-DIS-001; UC-DIS-01", ("DIS_UNSUPPORTED_IMAGE", "415 / 413", "Upload refused")),
("BR-DIS-002", "Constraint", "An image passes quality checks when: both sides ≥ 224 px; mean brightness between 40 and 220 on a 0–255 scale; and the variance of the Laplacian ≥ 400 (blur), measured on a copy resized to 512 px on the longest side with grey-level contrast normalised to a standard deviation of 50. Checks run in that order and only the first failure is reported. Blur threshold provisional until tuned on labelled farmer photos (AGN-DOC-16).",
 [("dis.quality.min_px", "224"), ("dis.quality.min_laplacian_var", "400 (provisional)"), ("dis.quality.brightness", "40–220")], "Poor photos cause wrong diagnoses; asking for a retake is cheaper.", s("08"),
 "FR-DIS-002; UC-DIS-01", ("DIS_POOR_QUALITY", "422", "Retake guidance: TOO_SMALL, BLURRED, TOO_DARK, TOO_BRIGHT")),
("BR-DIS-003", "Computation", "Confidence uses calibrated probabilities (temperature scaling per model version). The gate rejects the image when its leaf score < 0.50. The result is Unsure when top-1 probability < 0.60 or the margin between top-1 and top-2 < 0.15. Thresholds are stored in the model card of each version; initial values, tuned in AGN-DOC-16.",
 [("dis.gate.min_leaf_score", "0.50"), ("dis.unsure.min_top1", "0.60"), ("dis.unsure.min_margin", "0.15")], "No forced label when the model is not confident (AP-05).", s("08"),
 "FR-DIS-003, 004, 005; UC-DIS-01; NFR-DIS-AIQ-004", ("DIS_NOT_A_LEAF", "422", "Gate rejection; Unsure is a normal 200 result")),
("BR-DIS-004", "Constraint", "Diagnosis images and results are kept until the user deletes them or the account. They are used for model training only if the user has opted in (default off); consent can be withdrawn, which removes the images from future training sets. Labels record the labeller's role (farmer or expert).",
 [("dis.training.consent_default", "off")], "Field photos are valuable, but they are the farmer's data.", s("08"),
 "FR-DIS-007, FR-DIS-009; UC-DIS-02, UC-DIS-04", ("—", "—", "Non-consented images excluded from export")),
("BR-DIS-005", "Constraint", "A candidate model is promoted only if: held-out macro F1 ≥ 0.90 and not lower than the current version; field-set macro F1 not more than 1 point below the current version; ECE ≤ 0.05; p95 latency meets NFR-DIS-PERF-001; licence recorded. Rollback to the previous version is always allowed. The two most recent previous versions are kept in the local model store.",
 [("dis.promote.min_macro_f1", "0.90"), ("dis.promote.max_field_drop", "1 point"), ("dis.promote.max_ece", "0.05"), ("dis.store.keep_previous", "2")], "Prevents silent quality regressions while keeping rollback instant.", s("08"),
 "FR-DIS-011; UC-DIS-05", ("DIS_PROMOTION_REFUSED", "409", "Show failed criterion")),
# ---------------- MKT
("BR-MKT-001", "Constraint", "A market record is valid when: all key fields present; market and commodity map to the catalogue; trade date not in the future; prices in Rs/quintal and > 0; min ≤ modal ≤ max; arrivals ≥ 0 tonnes; modal price within 0.2× to 5× of the series' trailing 30-day median. Records failing any check are quarantined with the failed check name.",
 [("mkt.validate.outlier_band", "0.2× – 5× of 30-day median")], "Bad records corrupt charts, alerts and forecasts.", s("09"),
 "FR-MKT-003; UC-MKT-01", ("—", "—", "Quarantined, never published")),
("BR-MKT-002", "Constraint", "The natural key of a price record is (trade_date, market_id, commodity_id, variety, grade). Ingestion upserts on this key; a changed value from the source creates a new revision and keeps the previous one; an unchanged value changes nothing.",
 [("mkt.key", "trade_date, market_id, commodity_id, variety, grade")], "Makes retries, replays and backfills safe (AP-06).", s("09"),
 "FR-MKT-004, NFR-MKT-REL-001; UC-MKT-01, UC-MKT-02", ("—", "—", "Duplicate absorbed")),
("BR-MKT-003", "Timing", "A series is stale when no new record has arrived for more than 2 trading days, excluding the market's holidays. Stale series show a badge with the last data date; the assistant states staleness when quoting them.",
 [("mkt.stale.after", "2 trading days")], "Farmers must know when a price is old.", s("09"),
 "FR-MKT-014; UC-MKT-03, UC-MKT-04, UC-AST-03", ("—", "—", "Badge shown")),
("BR-MKT-004", "Computation", "A user may hold 20 armed alerts. An alert compares newly ingested modal prices with its threshold. It triggers when the price crosses to the alert side (or is already beyond it at first evaluation), producing one notification. It re-arms only after the price moves back past the threshold by 2% (hysteresis). Alerts expire after 90 days unless renewed.",
 [("mkt.alert.max_per_user", "20"), ("mkt.alert.hysteresis", "2%"), ("mkt.alert.expiry", "90 days")], "One useful notification per real crossing, no noise.", s("09", "14"),
 "FR-MKT-008; UC-MKT-05, UC-MKT-06", ("MKT_ALERT_LIMIT", "409", "Creation refused")),
("BR-MKT-005", "Constraint", "A model is published for a series only if its rolling-origin backtest (at least 8 folds) gives MASE < 1 against seasonal naive. Otherwise seasonal naive is published, flagged as baseline. Weekly models need ≥ 104 weeks of history, monthly models ≥ 36 months. Every forecast carries 80% and 95% intervals. A forecast not refreshed for 14 days is marked outdated.",
 [("mkt.backtest.min_folds", "8"), ("mkt.publish.max_mase", "< 1.0"), ("mkt.history.min_weeks", "104"), ("mkt.history.min_months", "36"), ("mkt.forecast.outdated_after", "14 days")], "Only forecasts that beat a trivial guess are worth showing.", s("10"),
 "FR-MKT-009, 010, 012; UC-MKT-07, UC-MKT-08; NFR-MKT-AIQ-001", ("—", "—", "Baseline published and labelled")),
("BR-MKT-006", "Computation", "An arrival series is intermittent when at least 30% of the weeks in its last 104 weeks have zero or missing arrivals; intermittent series are forecast with Croston, SBA or TSB. A dealer input-demand series becomes forecastable after 26 weeks of in-platform inquiry data. Classification is recomputed at each training run.",
 [("mkt.intermittent.zero_share", "≥ 30% of 104 weeks"), ("mkt.demand.min_weeks", "26")], "Standard methods fail on series with many zeros.", s("10"),
 "FR-MKT-011, FR-MKT-016; UC-MKT-07", ("—", "—", "Method family switched")),
("BR-MKT-007", "Timing", "All series retrain weekly, Sunday 02:00 IST. A series also retrains when its rolling 4-week MAPE exceeds its backtest MAPE by more than 50%, at most once per series per day.",
 [("mkt.retrain.schedule", "Sun 02:00 IST"), ("mkt.drift.threshold", "+50% MAPE"), ("mkt.drift.max_per_day", "1")], "Keeps forecasts current without retraining storms.", s("10"),
 "FR-MKT-013; UC-MKT-07", ("—", "—", "—")),
# ---------------- COM
("BR-COM-001", "Constraint", "Post title 10–150 characters; body 1–5,000 characters; 1–5 crop tags; up to 4 images (JPEG/PNG, 5 MB each). Comments 1–2,000 characters. Per user per day: 10 posts and 100 comments.",
 [("com.post.title", "10–150"), ("com.post.body_max", "5,000"), ("com.post.images_max", "4"), ("com.comment.max", "2,000"), ("com.rate.posts_per_day", "10"), ("com.rate.comments_per_day", "100")], "Keeps content readable and limits spam.", s("11", "15"),
 "FR-COM-001, FR-COM-002; UC-COM-01, UC-COM-02", ("COM_LIMIT_EXCEEDED", "422 / 429", "Specific limit shown")),
("BR-COM-002", "Constraint", "A user has at most one vote (+1 or −1) per post or comment. Voting the same way again removes the vote. Users cannot vote on their own content.",
 [], "Scores must reflect distinct people.", s("11"), "FR-COM-003; UC-COM-03", ("COM_SELF_VOTE", "403", "Vote refused")),
("BR-COM-003", "Timing", "Authors may edit a post or comment within 30 minutes of creation; edited items show Edited. Authors may delete their own content at any time: items with replies become a [deleted] placeholder, others are removed. Content hidden by a moderator cannot be edited.",
 [("com.edit.window", "30 min")], "Allows fixing mistakes without rewriting answered questions.", s("11"),
 "FR-COM-010; UC-COM-01", ("COM_EDIT_WINDOW_CLOSED", "409", "Edit refused")),
("BR-COM-004", "Authorization", "Only users with a current Expert verification may verify an answer. An expert cannot verify their own comment. A post can have at most 3 verified answers. The verifying expert or a moderator can revoke a verification.",
 [("com.verify.max_per_post", "3")], "The verified badge must mean independent expert review.", s("11"),
 "FR-COM-006; UC-COM-05", ("COM_VERIFY_FORBIDDEN", "403", "Verification refused")),
("BR-COM-005", "Constraint", "A post is held for moderation when it matches the blocked-term list, or contains an external link and the author's account is younger than 7 days. An item is hidden automatically when reported by 3 distinct users within 24 hours. One report per user per item; at most 20 reports per user per day.",
 [("com.hold.new_account_link_age", "7 days"), ("com.autohide.reports", "3 in 24 h"), ("com.report.per_day", "20")], "Stops spam and abuse quickly while keeping humans in charge.", s("11", "13", "12"),
 "FR-COM-007, FR-COM-008, FR-MSG-012, FR-DLR-008; UC-COM-01, UC-COM-06", ("COM_ALREADY_REPORTED", "409", "Report refused")),
("BR-COM-006", "Authorization", "Sanctions follow a ladder for upheld violations within a rolling 90 days: 1st warning; 2nd 24-hour posting and messaging suspension; 3rd 7-day suspension; further violations go to an Administrator for permanent suspension. Severe violations (harassment, illegal content, threats) may skip steps with a recorded reason.",
 [("com.sanction.window", "90 days")], "Predictable, fair moderation.", s("11", "02"),
 "FR-COM-007; UC-COM-07", ("—", "—", "Sanction applied and notified")),
# ---------------- DLR
("BR-DLR-001", "Constraint", "Dealer search radius defaults to 10 km; allowed values are 5, 10, 25 and 50 km. The origin is the device location when permitted, otherwise the centre of the user's profile district.",
 [("dlr.radius.default", "10 km"), ("dlr.radius.options", "5, 10, 25, 50 km")], "Matches realistic travel distances for farmers.", s("12"),
 "FR-DLR-003; UC-DLR-02", ("DLR_INVALID_RADIUS", "422", "Request refused")),
("BR-DLR-002", "Computation", "Ranking score = 0.5 × (1 − distance / radius) + 0.3 × (Bayesian rating / 5) + 0.2 × verified, where Bayesian rating = (5 × 3.5 + sum of ratings) / (5 + number of ratings) and verified is 1 when the dealer's verification is current, else 0. Ties are broken by distance.",
 [("dlr.rank.weights", "0.5 distance, 0.3 rating, 0.2 verified"), ("dlr.rank.prior_mean", "3.5"), ("dlr.rank.prior_weight", "5")], "Near, trusted, well-rated dealers first; few ratings do not dominate.", s("12"),
 "FR-DLR-004; UC-DLR-02", ("—", "—", "—")),
("BR-DLR-003", "Constraint", "A farmer may review a dealer once, and only after a conversation in which the dealer has replied at least once. The review can be edited. Rating 1–5; optional text up to 1,000 characters. Dealers cannot review themselves.",
 [("dlr.review.text_max", "1,000")], "Reviews must come from real interactions.", s("12", "13"),
 "FR-DLR-006; UC-DLR-03", ("DLR_REVIEW_NOT_ELIGIBLE", "403", "Review refused; offer edit if one exists")),
("BR-DLR-004", "Constraint", "The Dealer role is granted only after licence verification (BR-IDN-005). Verification is current until the licence expiry date recorded at verification. After expiry the listing stays visible with \u201cverification expired\u201d and verified = 0 in ranking until re-verified.",
 [], "The badge must reflect a currently valid licence.", s("12", "02"),
 "FR-DLR-002; UC-IDN-04, UC-IDN-05, UC-DLR-01", ("—", "—", "Badge removed on expiry")),
# ---------------- MSG
("BR-MSG-001", "Authorization", "Who may start a one-to-one conversation: Farmer → Farmer, Expert, Dealer: allowed. Expert → Farmer, Expert: allowed. Dealer → Farmer: only if that farmer has previously started a conversation with the dealer. Dealer → Dealer, Dealer → Expert: not allowed. Moderator and Administrator → anyone: allowed (official messages). Either party blocking the other overrides all of the above.",
 [], "Keeps advice open while preventing dealer spam (resolves OQ-UC-01).", s("13"),
 "FR-MSG-001; UC-MSG-01, UC-DIS-03, UC-DLR-04", ("MSG_NOT_PERMITTED", "403", "Neutral refusal message")),
("BR-MSG-002", "Constraint", "Group conversations are created by Experts or Administrators, hold at most 50 participants, have one owner and up to 3 group admins. A user may belong to at most 20 groups.",
 [("msg.group.max_participants", "50"), ("msg.group.max_admins", "3"), ("msg.group.max_per_user", "20")], "Village-scale groups without becoming broadcast channels.", s("13"),
 "FR-MSG-002; UC-MSG-04", ("MSG_GROUP_LIMIT", "409", "Refused")),
("BR-MSG-003", "Timing", "A sender may edit a message within 15 minutes and delete it for everyone within 60 minutes; delete-for-me is always allowed. Edit history is kept 90 days for moderation.",
 [("msg.edit.window", "15 min"), ("msg.delete_all.window", "60 min"), ("msg.edit_history.retention", "90 days")], "Allows corrections while protecting what others relied on.", s("13"),
 "FR-MSG-009; UC-MSG-05", ("MSG_WINDOW_CLOSED", "409", "Refused")),
("BR-MSG-004", "Constraint", "Text up to 4,000 characters; one attachment per message; images follow BR-DIS-001 limits; voice notes follow BR-VOX-001 limits. A user may send at most 30 messages per minute.",
 [("msg.text.max", "4,000"), ("msg.attachments.max", "1"), ("msg.rate.per_minute", "30")], "Bounded payloads and spam control.", s("13", "15"),
 "FR-MSG-003; UC-MSG-02", ("MSG_LIMIT_EXCEEDED", "422 / 429", "Refused")),
("BR-MSG-005", "Constraint", "Per recipient, message state only moves forward: SENT → DELIVERED → READ. A receipt for a lower or equal state is ignored. In groups the sender sees delivered-to-all and read-by-count.",
 [], "Consistent receipts despite out-of-order delivery.", s("13"),
 "FR-MSG-005; UC-MSG-03", ("—", "—", "Ignored")),
("BR-MSG-006", "Authorization", "A blocked user cannot send one-to-one messages to, or start conversations with, the blocker; refusal is neutral (does not reveal the block). Existing history remains. In shared groups the blocker does not see the blocked user's messages.",
 [], "Safety for users facing harassment.", s("13"),
 "FR-MSG-010; UC-MSG-01, UC-MSG-02, UC-MSG-06", ("MSG_NOT_PERMITTED", "403", "Same code as BR-MSG-001")),
("BR-MSG-007", "Computation", "One notification per source event ID. Message notifications collapse to one unread notification per conversation (count updated). No message notification is created while the recipient is viewing that conversation. Users can disable types price_alert, reply, verification, diagnosis and message; moderation and security notifications cannot be disabled. Notifications are kept 90 days.",
 [("msg.notify.retention", "90 days")], "Useful, non-repetitive notifications.", s("14"),
 "FR-MSG-013, 014; UC-MSG-07, UC-MKT-06", ("—", "—", "Duplicate dropped")),
("BR-MSG-008", "Computation", "When a farmer asks for an expert, up to 5 verified experts are suggested, ordered by: expertise in the crop concerned, same district, same state, then median first-reply time over 30 days. The farmer always chooses explicitly; nothing is sent automatically.",
 [("msg.expert_suggest.max", "5")], "Relevant help fast, without unsolicited sharing (resolves OQ-UC-02).", s("13", "03"),
 "FR-DIS-008, FR-AST-004; UC-DIS-03, UC-AST-01", ("—", "—", "—")),
# ---------------- VOX
("BR-VOX-001", "Constraint", "Audio for transcription is 1–60 seconds and at most 5 MB, in WebM/Opus, WAV or M4A; a measured duration up to 60.5 s is accepted because codecs add padding to a 60-second recording. It is normalised to 16 kHz mono before transcription.",
 [("vox.audio.max_seconds", "60"), ("vox.audio.max_size", "5 MB"), ("vox.audio.formats", "WebM/Opus, WAV, M4A")], "Bounded latency and memory for the speech model.", s("07"),
 "FR-VOX-001, FR-VOX-008; UC-VOX-01", ("VOX_AUDIO_INVALID", "422", "Refused; text fallback offered")),
("BR-VOX-002", "Computation", "When mean transcription confidence is below 0.70, the user must confirm or edit the transcript before it is used. Initial value; tuned in AGN-DOC-15.",
 [("vox.stt.min_confidence", "0.70 (initial)")], "A misheard question gives a wrong answer.", s("07", "04"),
 "FR-VOX-006; UC-AST-02, UC-VOX-01", ("—", "200", "Confirmation required flag")),
("BR-VOX-003", "Computation", "When language detection probability is below 0.80, or the detected language is not one of en, hi, kn, te, ta, the user's preferred language is used. Both values are logged.",
 [("vox.langid.min_probability", "0.80")], "Short utterances are often misdetected.", s("07"),
 "FR-VOX-002; UC-VOX-01", ("—", "—", "Fallback applied")),
# ---------------- PLT
("BR-PLT-001", "Constraint", "Gateway limits: 120 requests per minute per authenticated user; 30 per minute per IP for unauthenticated endpoints. Module limits (BR-AST-006, BR-COM-001, BR-MSG-004) apply in addition. Responses carry Retry-After.",
 [("plt.rate.user_per_min", "120"), ("plt.rate.anon_ip_per_min", "30")], "Fair use and abuse protection.", s("01"),
 "NFR-PLT-SEC-004", ("PLT_RATE_LIMITED", "429", "Retry-After header")),
("BR-PLT-002", "Constraint", "Audited actions: login success and failure, lockout, logout-all, password change and reset, role and verification decisions, suspension and reactivation, moderation decisions, corpus changes, model promotion and rollback, data backfill and replay, account deletion. Each entry records actor ID, actor role, action, target type, target ID, outcome, reason, correlation ID and timestamp. The log is append-only and kept 1 year.",
 [("plt.audit.retention", "1 year")], "Accountability for privileged and security-relevant actions.", "All services (via audit events)",
 "FR-IDN-010; UC-IDN-05, UC-IDN-07, UC-AST-05, UC-DIS-05, UC-MKT-02, UC-COM-07", ("—", "—", "—")),
]

assert [r[0] for r in R] == list(BR.keys()), "Catalogue and registry differ"

LBL = ParagraphStyle("lbl4", parent=S["cellb"], textColor=GREEN)


def rule_block(r):
    rid, typ, stmt, params, why, enf, tr, (code, http, beh) = r
    total = A4[0] - 40*mm
    ptxt = "<br/>".join(f"<font name='Mono' size='7.6'>{k}</font> = {v}" for k, v in params) if params else "None"
    rows = [
        [Paragraph(f"{rid} — {BR[rid]} <font size='7.5' color='#CFE3D6'>&nbsp;&nbsp;[{typ}]</font>", ParagraphStyle("rh", parent=S["th"], fontSize=9)), ""],
        [Paragraph("Rule", LBL), Paragraph(stmt, S["cell"])],
        [Paragraph("Parameters", LBL), Paragraph(ptxt, S["cell"])],
        [Paragraph("Rationale", LBL), Paragraph(why, S["cell"])],
        [Paragraph("Enforced by", LBL), Paragraph(enf, S["cell"])],
        [Paragraph("Traces to", LBL), Paragraph(tr, S["cell"])],
        [Paragraph("On violation", LBL), Paragraph(f"<b>{code}</b> · HTTP {http} · {beh}" if code != "—" else beh, S["cell"])],
    ]
    t = Table(rows, colWidths=[0.2*total, 0.8*total])
    t.setStyle(TableStyle([
        ("SPAN", (0, 0), (1, 0)), ("BACKGROUND", (0, 0), (-1, 0), GREEN), ("BACKGROUND", (0, 1), (0, -1), GREEN_L),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOX", (0, 0), (-1, -1), 0.6, RULE),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]))
    return [KeepTogether([t]), SP(9)]


GROUPS = [("IDN", "M0 — Identity, Profiles and Platform"), ("AST", "M1 — Agricultural AI Assistant"),
          ("DIS", "M2 — Crop Disease Detection"), ("MKT", "M3 — Market Intelligence and Forecasting"),
          ("COM", "M4 — Farmer Community"), ("DLR", "M5 — Geospatial Dealer Discovery"),
          ("MSG", "M6 — In-App Messaging and Notifications"), ("VOX", "M7 — Multilingual Voice"),
          ("PLT", "Platform-wide")]

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: {len(R)} business rules with parameters, enforcement, traceability and violation responses; resolves OQ-UC-01 and OQ-UC-02"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "BR-DIS-002: blur measured on a 512 px, contrast-normalised copy with a provisional threshold of 400, and a fixed order of checks (found by the AGN-DOC-16 prototype)"],
             ["1.2", "20 Dec 2026", "AgroNova Engineering", "OQ-UC-03 resolved in AGN-DOC-20: experts see only the turns a farmer chooses to share"],
             ["1.3", "20 Dec 2026", "AgroNova Engineering", "BR-VOX-001: up to 0.5 s of codec padding accepted (a 60 s Opus recording measures 60.008 s; found by AGN-DOC-23 boundary tests)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose"),
          P("This catalogue is the single source of truth for every policy, limit, threshold and formula in AgroNova. "
            "Requirements (AGN-DOC-02) and use cases (AGN-DOC-03) refer to rules by ID instead of repeating values, so "
            "a value changes in exactly one place. Each rule names the service that enforces it and the error code "
            "returned when it is violated; AGN-DOC-06 uses these codes in the API error model."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-01 Project Blueprint (v1.1)", "Terminology, service IDs (SVC-01 to SVC-15)"],
             ["AGN-DOC-02 Product Requirements Document", "Requirements that defer values to rules here"],
             ["AGN-DOC-03 Use Case Model", "Introduced the rule IDs used here; open questions OQ-UC-01 and 02 resolved here"],
             ["AGN-DOC-06 API and Event Contracts", "Uses the error codes in Section 12"],
             ["AGN-DOC-14, 15, 16, 17", "Tune the values marked initial"],
             ["AGN-DOC-23 QA Test Scenarios", "Boundary tests for every parameter"]],
            [0.38, 0.62]),
          H2("1.4 Rule types"),
          T(["Type", "Meaning"],
            [["Constraint", "A condition data or actions must satisfy"],
             ["Authorization", "Who may perform an action"],
             ["Timing", "Windows, lifetimes, schedules and retention"],
             ["Computation", "A formula or decision procedure that derives a value"]],
            [0.2, 0.8], bold_first=True),
          H2("1.5 Change policy"),
          P("Rule IDs are permanent: a rule is retired, never renumbered or reused. Values marked <i>initial</i> may be "
            "tuned by the listed design document; any change to a parameter is made in configuration under its key, "
            "recorded in this catalogue's version history, and covered by an updated boundary test. Parameter keys use "
            "the form &lt;module&gt;.&lt;area&gt;.&lt;name&gt; and are read by services from versioned configuration, "
            "never hard-coded."),
          PageBreak()]

for i, (code, title) in enumerate(GROUPS):
    rules = [r for r in R if r[0].split("-")[1] == code]
    story += [H1(f"{i + 2}. {title}")]
    for r in rules:
        story += rule_block(r)
    story += [PageBreak()]

n = len(GROUPS) + 2
story += [H1(f"{n}. Messaging Permission Matrix"),
          P("Visual form of BR-MSG-001: who may start a one-to-one conversation (row starts, column receives)."),
          T(["Starts \\ Receives", "Farmer", "Expert", "Dealer", "Moderator", "Administrator"],
            [["Farmer", "Yes", "Yes", "Yes", "No", "No"],
             ["Expert", "Yes", "Yes", "No", "No", "No"],
             ["Dealer", "If farmer started before", "No", "No", "No", "No"],
             ["Moderator", "Yes", "Yes", "Yes", "Yes", "Yes"],
             ["Administrator", "Yes", "Yes", "Yes", "Yes", "Yes"]],
            [0.2, 0.2, 0.15, 0.15, 0.15, 0.15], bold_first=True),
          P("Replies within an existing conversation are always allowed unless a block applies (BR-MSG-006).", "small"),
          H1(f"{n + 1}. Error Code Index"),
          P("Codes have the form &lt;MOD&gt;_&lt;REASON&gt;. AGN-DOC-06 returns them in the standard error body together "
            "with the HTTP status shown."),
          T(["Error code", "HTTP", "Rule"],
            sorted({(c.strip(), h, r[0]) for r in R for c in r[7][0].split("/") if r[7][0] != "—" for h in [r[7][1]]}),
            [0.45, 0.2, 0.35]),
          H1(f"{n + 2}. Parameter Index"),
          T(["Key", "Value", "Rule"], [[f"<font name='Mono' size='7.6'>{k}</font>", v, r[0]] for r in R for k, v in r[3]],
            [0.45, 0.3, 0.25]),
          H1(f"{n + 3}. Decisions and Open Questions"),
          T(["ID", "Item", "Status"],
            [["OQ-UC-01", "Dealers may message a farmer only after the farmer has started a conversation (BR-MSG-001)", "Resolved"],
             ["OQ-UC-02", "Experts are suggested by crop, district, state and reply time; the farmer chooses (BR-MSG-008)", "Resolved"],
             ["OQ-UC-03", "Visibility of assistant sessions to experts on escalation", "Resolved — AGN-DOC-20 §7: only turns the farmer chooses to share"],
             ["OQ-BR-01", "Tuned values of initial thresholds (AST-001, DIS-002, DIS-003, VOX-002)", "Open — AGN-DOC-14, 15, 16"]],
            [0.13, 0.67, 0.2])]

if MAIN:
    build(doc, story)
    print("ok", len(R))
