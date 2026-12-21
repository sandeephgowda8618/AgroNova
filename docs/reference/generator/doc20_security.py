import sys, json, os
from agn_style import *
from registry import SERVICES, EVENTS
import infra

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused20.pdf"
doc = AGNDoc(OUT, "AGN-DOC-20", "Security and\nAuthorization Design", "1.1", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
SR = json.load(open(os.path.join(HERE, "security_results.json")))
AZ = json.load(open(os.path.join(HERE, "authz_matrix.json")))
ROLES = ["ANON", "FARMER", "EXPERT", "DEALER", "MODERATOR", "ADMIN"]
assert any(k[0].startswith("agn:identity:revoked") for k in infra.REDIS_KEYS)

# authorization summary per module, derived from the contract matrix
def module(path):
    if path == "/ws": return "Messaging"
    p = path.split("/")[3]
    return {"auth": "Identity", "admin": "Administration", "users": "Identity", "me": "Identity", "verification": "Identity", "profile": "Profile",
            "catalogue": "Reference", "assistant": "Assistant", "diagnoses": "Disease", "markets": "Market", "prices": "Market", "alerts": "Market",
            "forecasts": "Market", "posts": "Community", "comments": "Community", "reports": "Community", "dealers": "Dealers", "inquiries": "Dealers",
            "conversations": "Messaging", "messages": "Messaging", "notifications": "Notifications", "media": "Media",
            "profiles": "Profile", "experts": "Profile", "verifications": "Identity", "reviews": "Dealers", "notification-preferences": "Notifications",
            "moderation": "Community", "votes": "Community", "blocks": "Messaging", "commodities": "Market"}[p]
summary = {}
for k, v in AZ.items():
    m = module(k.split()[1]); s = summary.setdefault(m, {"n": 0, **{r: 0 for r in ROLES}})
    s["n"] += 1
    for r in ROLES: s[r] += v[r]

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: threat model, authentication, authorization, service credentials (OQ-API-02), privacy and DPDP (OQ-UC-03, OQ-TXN-01), data protection, secrets, OWASP Top 10:2025 checklist, supply chain; validated by a prototype ({sum(r['ok'] for r in SR)} of {len(SR)} checks)"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "OQ-SEC-01 decided by the product owner: no age confirmation at registration; revisit before any real deployment"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose and scope"),
          P("This document specifies how AgroNova protects accounts, data and services. It covers NFR-PLT-SEC-001 to 008, "
            "FR-IDN-001 to 010 and BR-IDN-001 to 007, BR-PLT-001 and BR-PLT-002, and resolves OQ-API-02 (service "
            "credentials), OQ-UC-03 (what experts see on escalation) and OQ-TXN-01 (confirming erasure)."),
          H2("1.3 Changes made to other documents"),
          T(["Document", "Change", "Reason"],
            [["AGN-DOC-11 v1.2", "Redis key agn:identity:revoked:*", "§4.4: FR-IDN-009 requires suspended users' tokens to be rejected immediately; revoking refresh tokens alone leaves a valid access token for up to 15 minutes"],
             ["AGN-DOC-07 v1.2", "ST-01 actions set the revocation key", "§4.4"],
             ["AGN-DOC-04 v1.2", "OQ-UC-03 marked resolved", "§7.3"],
             ["AGN-DOC-18 v1.1", "Account deletion cited as BR-IDN-007 (was BR-PLT-001)", "Error found while preparing this document"]],
            [0.18, 0.32, 0.5]),
          PageBreak()]

story += [H1("2. Assets and Trust Boundaries"),
          T(["Asset", "Why it matters", "Where it lives"],
            [["Credentials and tokens", "Account takeover", "identity-service (hashes, refresh token hashes); clients (tokens)"],
             ["Personal data: mobile, e-mail, location, land size, crops", "DPDP Act; farmer trust", "identity, profile"],
             ["Leaf photos, voice audio, messages, assistant history", "Private; may reveal identity or location", "media (MinIO), messaging, assistant"],
             ["Verification documents (identity proof, licences)", "Highly sensitive", "media, readable by Administrators only"],
             ["Audit log", "Accountability; DPDP evidence", "identity-service, append-only"],
             ["Signing keys and service keys", "Forge any identity", "Secrets directory, never in the repository"],
             ["Models and corpus", "Wrong advice if tampered", "Model store with pinned hashes; knowledge-service"]],
            [0.3, 0.27, 0.43]),
          T(["Boundary", "Crosses it", "Control"],
            [["Internet or LAN → gateway", "Browsers", "TLS, JWT validation, revocation check, rate limits, body limits"],
             ["Gateway → services", "Requests with user identity", "Only the gateway publishes ports; services re-check roles and ownership"],
             ["Service → service", "gRPC calls", "Signed service tokens limited to the call table (§6)"],
             ["Services → Kafka, PostgreSQL, Redis, MinIO", "Data", "Per-service credentials and grants (ADR-007), private Docker network"],
             ["Containers → macOS host (llama-server)", "Prompts and completions", "Host server bound to the Docker bridge address only, no remote access"],
             ["Developer machine → internet", "Model and package downloads", "Pinned versions and hashes (§10)"]],
            [0.28, 0.25, 0.47]),
          H1("3. Threat Model"),
          T(["Threat (STRIDE)", "Example", "Mitigation", "Section"],
            [["Spoofing", "Stolen refresh token used from another device", "Rotation with family revocation on reuse", "§4.3"],
             ["Spoofing", "One service impersonates another", "Per-service signing keys, audience-bound tokens", "§6"],
             ["Tampering", "Roles edited inside a token", "EdDSA signatures verified against JWKS", "§4.2"],
             ["Tampering", "Model file swapped on disk", "SHA-256 pinned in the model manifest, checked at load", "§10"],
             ["Repudiation", "Administrator denies suspending a user", "Append-only audit log with actor and correlation id (BR-PLT-002)", "§8"],
             ["Information disclosure", "Farmer reads another farmer's diagnosis by id", "Object-level checks; 404 for records not visible", "§5.2"],
             ["Information disclosure", "Exact location of a farmer exposed", "District-level display by default (NFR-PLT-SEC-008)", "§7"],
             ["Information disclosure", "Personal data in logs", "Redaction in the log formatter (AGN-DOC-19 §9.1)", "§8"],
             ["Denial of service", "Login flooding, decompression-bomb images", "Lockouts (BR-IDN-006), rate limits, pixel limits", "§4.1, §9"],
             ["Elevation of privilege", "Farmer calls an admin endpoint", "Gateway role gate plus service check, deny by default", "§5"],
             ["Prompt injection", "Corpus text instructs the model", "Passages treated as data; output verified (AGN-DOC-14 §9)", "§9"]],
            [0.17, 0.3, 0.4, 0.13]),
          PageBreak()]

story += [H1("4. Authentication"),
          H2("4.1 Passwords and sign-in"),
          T(["Control", "Design"],
            [["Hashing", "Argon2id, memory 64 MiB, 3 passes, parallelism 2, 16-byte salt (NFR-PLT-SEC-006); about 80 ms per hash; parameters stored in the hash so they can be raised later, with rehash at next login"],
             ["Password rule", "BR-IDN-002: 10+ characters with a letter and a digit, not in the 10,000-entry breached list, not containing the mobile number or e-mail name"],
             ["Lockout", "BR-IDN-006: 5 failures per account in 15 minutes lock it for 15 minutes; 20 per IP block the IP (Q-IDN-002, agn:identity:lockout:ip:*)"],
             ["Enumeration", "Login and reset requests answer identically whether or not the account exists; timing equalised by hashing a dummy password"],
             ["Reset", "BR-IDN-004: 30-minute single-use token, newest only, 3 requests per hour; stored as a SHA-256 hash; all refresh tokens revoked after a reset"]],
            [0.17, 0.83], bold_first=True),
          H2("4.2 Access tokens and keys"),
          T(["Aspect", "Design"],
            [["Format", "JWT, EdDSA (Ed25519), header kid and typ at+jwt"],
             ["Claims", "iss, aud = agronova-api, sub, roles, sid (session), iat, nbf, exp = iat + 15 min (BR-IDN-003), jti"],
             ["Verification", "Gateway against the JWKS from API-02-006 (cached 10 minutes); services verify again with the same library; only EdDSA accepted; 30 s clock leeway"],
             ["Key rotation", "New key published in the JWKS 7 days before it signs; old key kept 1 day after its last token expires; quarterly rotation"],
             ["Client storage", "Access token in memory; refresh token in an HttpOnly, Secure, SameSite=Strict cookie scoped to /api/v1/auth"]],
            [0.17, 0.83], bold_first=True),
          H2("4.3 Refresh tokens and sessions"),
          P("Refresh tokens are 256-bit random values stored only as SHA-256 hashes, single-use and rotated on every "
            "refresh (Q-IDN-003). Using an already-used token revokes its whole family (Q-IDN-004), which also logs out the "
            "legitimate holder: this is intended, because the server cannot tell the thief from the owner. At most 5 "
            "active families per user; a sixth login revokes the oldest (BR-IDN-003)."),
          H2("4.4 Immediate revocation"),
          P("FR-IDN-009 requires a suspended user's tokens to be rejected immediately, and logout should end the session at "
            "once. Revoking refresh tokens is not enough, because an access token stays valid until it expires. "
            "identity-service therefore writes agn:identity:revoked:user:&lt;id&gt; on suspension or deletion, and "
            "agn:identity:revoked:sid:&lt;sid&gt; on logout, each expiring after 15 minutes, the longest life of any "
            "access token. The gateway checks both keys after verifying the signature (measured cost 0.26 ms per request "
            "including the signature check). If Redis is unavailable the gateway still verifies signatures but cannot "
            "check revocation; that window is limited to 15 minutes and raised as an alert (AGN-DOC-19)."),
          PageBreak()]

story += [H1("5. Authorization"),
          H2("5.1 Role gate"),
          P(f"Every one of the {len(AZ)} endpoints in AGN-DOC-06 declares Public, User (any active account) or named "
            "roles. The gateway applies the role gate and each service applies it again, so a misconfigured route cannot "
            "expose a handler (NFR-PLT-SEC-002). Anything not declared is denied. The matrix below is generated from the "
            "contract; its full form (authz_matrix.json) drives the contract tests of AGN-DOC-22."),
          T(["Module", "Endpoints"] + ["Anonymous", "Farmer", "Expert", "Dealer", "Moderator", "Admin"],
            [[m, str(v["n"])] + [str(v[r]) for r in ROLES] for m, v in sorted(summary.items())],
            [0.2, 0.1] + [0.115] * 6),
          P("Cells give the number of endpoints of the module each role may call.", "small"),
          H2("5.2 Object-level rules"),
          T(["Record", "Who may read", "Who may change"],
            [["Profile", "Owner; others see display name, district, crops and expertise only", "Owner"],
             ["Diagnosis and its photo", "Owner; an expert in a conversation where the owner shared it; Administrator", "Owner (labels, consent)"],
             ["Assistant session", "Owner only; shared turns become message content (§7.3)", "Owner"],
             ["Conversation and messages", "Participants (BR-MSG-001); Moderator on a report", "Sender edits within its window; Moderator hides"],
             ["Post and comment", "Everyone signed in unless hidden; author and Moderator see hidden", "Author; Moderator; Expert verifies answers"],
             ["Dealer listing", "Everyone signed in", "The dealer; Administrator"],
             ["Review", "Everyone signed in", "Author, once; Moderator hides"],
             ["Price alert", "Owner", "Owner"],
             ["Verification documents", "Administrators reviewing the application", "Applicant until submitted"]],
            [0.22, 0.48, 0.3]),
          P("A record the caller may not see returns 404, not 403, so ids cannot be probed. Ownership is checked in the "
            "query itself (WHERE user_id = :caller), not after loading.", "small"),
          H1("6. Service-to-Service Authentication"),
          P("This resolves OQ-API-02. Options were mutual TLS with a local certificate authority, or signed service tokens. "
            "On one machine with one Docker network, mutual TLS adds certificate issuance and rotation for every service "
            "with little extra protection, so AgroNova uses signed service tokens, keeping mutual TLS as the upgrade if "
            "services ever run on separate hosts."),
          T(["Aspect", "Design"],
            [["Keys", "One Ed25519 key pair per service, generated at setup into the secrets directory; public keys distributed to all services"],
             ["Token", "iss = sub = caller service id, aud = callee service id, exp = 5 minutes, sent as gRPC metadata authorization with x-caller-service"],
             ["Acceptance", "Callee verifies signature and audience and that the caller → callee pair is in the AGN-DOC-05 §6.1 call table; anything else is PERMISSION_DENIED"],
             ["User context", "The user's access token travels alongside; the callee authorizes the user for user-scoped operations"],
             ["Kafka, PostgreSQL, Redis, MinIO", "Separate credentials per service; Kafka ACLs allow each service to produce only its own topics and consume only its subscriptions"]],
            [0.2, 0.8], bold_first=True),
          PageBreak()]

story += [H1("7. Privacy and the DPDP Act"),
          H2("7.1 Position"),
          P("India's Digital Personal Data Protection Act, 2023 applies through the DPDP Rules, 2025, notified in November "
            "2025 with an 18-month phased start: most operational duties (notice, security safeguards, breach "
            "notification, retention, rights) apply from 13 May 2027. AgroNova is not deployed, but it is designed now as "
            "if it were a Data Fiduciary so that nothing has to be retrofitted. Legal review before any real deployment is "
            "OQ-SEC-02."),
          T(["Duty", "Design"],
            [["Notice and consent", "Plain-language notice in all five languages at registration, stating each purpose; separate opt-ins for location sharing, training use of photos (BR-DIS-004) and notifications"],
             ["Purpose limitation", "Photos used for training only with opt-in; assistant history used only to answer the user"],
             ["Rights: access, correction, erasure", "Profile export and correction in the app; deletion per BR-IDN-007, completed within 7 days (well inside the 90-day limit)"],
             ["Security safeguards", "Sections 4 to 6, 8 and 10"],
             ["Breach", "Runbook: inform affected users without delay in their language; detailed report to the Data Protection Board within 72 hours"],
             ["Retention", "Per-table retention in AGN-DOC-09; audit log 1 year (BR-PLT-002)"],
             ["Children", "Verifiable parental consent is required for under-18s and AgroNova has no such flow. Product owner decision (20 Dec 2026): no age confirmation while AgroNova is not deployed; to be revisited with OQ-SEC-02 before any real deployment"],
             ["Grievance", "Contact in the app's About page; complaints recorded and answered"]],
            [0.22, 0.78], bold_first=True),
          H2("7.2 Data minimisation and location"),
          P("Only mobile or e-mail is required at registration. Location is optional; other users see district only "
            "unless the user opts in (NFR-PLT-SEC-008). Photos are stored without EXIF (BR-DIS-001). Land size is optional "
            "and never shown to others."),
          H2("7.3 Expert escalation (OQ-UC-03)"),
          P("Experts do not see assistant sessions. When a farmer escalates, the app shows the session's turns with check "
            "boxes, none selected; only the turns the farmer selects are copied into the first message of the conversation "
            "with the expert. The expert sees exactly what was sent, the farmer can see what was shared, and later turns "
            "stay private."),
          H2("7.4 Confirming erasure (OQ-TXN-01)"),
          P("Each of the 8 services that consumes identity.user.deleted.v1 emits platform.audit.recorded.v1 with action "
            "ERASURE_COMPLETED, the pseudonymous user id and its own service name after erasing. identity-service's daily "
            "job compares, for each deletion older than 24 hours, the services that reported with the 8 expected; a "
            "deletion still incomplete after 6 days raises an alert so the 7-day promise in BR-IDN-007 is kept. No new "
            "table or event type is needed: audit_log records source_service."),
          H1("8. Data Protection and Secrets"),
          T(["Area", "Design"],
            [["In transit", "TLS at the gateway (local certificate from a development CA); internal traffic stays on a private Docker network with no published ports except the gateway, Grafana and developer tools"],
             ["At rest", "PostgreSQL data, MinIO and model files on the encrypted macOS volume (FileVault); MinIO server-side encryption for verification documents"],
             ["Database access", "scram-sha-256; one role per service with grants only on its own database (ADR-007); no superuser in application code"],
             ["Secrets", "Files in a git-ignored secrets directory mounted as Docker secrets; .env.example holds names only; the Hugging Face token is read from the environment at download time and never written to a file in the repository"],
             ["Secret scanning", "Pre-commit hook and CI scan (gitleaks); the prototype scan found nothing in the project files"],
             ["Audit log", "Append-only (no UPDATE or DELETE grants for the application role); kept 1 year"],
             ["Logs", "Redaction of mobile numbers, e-mail, tokens and secrets (AGN-DOC-19 §9.1)"]],
            [0.17, 0.83], bold_first=True),
          PageBreak()]

story += [H1("9. Application Security Checklist (OWASP Top 10:2025)"),
          T(["Category", "AgroNova control", "Verified by"],
            [["A01 Broken Access Control", "Role gate at gateway and service; object-level rules in queries; 404 for invisible records; no server-side fetches of user-supplied URLs (SSRF)", "Authorization matrix tests; IDOR tests"],
             ["A02 Security Misconfiguration", "Only the gateway exposed; debug off; security headers (CSP, HSTS, X-Content-Type-Options, frame-ancestors none); default credentials changed at setup", "Configuration test in CI"],
             ["A03 Software Supply Chain Failures", "Pinned dependencies with hashes, image digests, model file hashes, SBOM, vulnerability scans (§10)", "CI gates (AGN-DOC-21)"],
             ["A04 Cryptographic Failures", "Argon2id; Ed25519 tokens; TLS; random tokens from the OS generator; hashes for refresh and reset tokens", "Unit tests"],
             ["A05 Injection", "Parameterised SQL only (AGN-DOC-10); Pydantic validation; output encoding in React; no shell calls with user input", "Static analysis (bandit, semgrep)"],
             ["A06 Insecure Design", "Threat model (§3); abuse cases in AGN-DOC-23; rate limits per module", "Design review"],
             ["A07 Authentication Failures", "Lockouts, breached-password check, rotation with reuse detection, immediate revocation", "Security tests"],
             ["A08 Software or Data Integrity Failures", "Signed tokens, CloudEvents schema validation, model hash checks, no deserialisation of untrusted pickles (ONNX/GGUF/safetensors only)", "Tests; model loader check"],
             ["A09 Security Logging and Alerting Failures", "Audit log (BR-PLT-002); alerts for lockout spikes and erasure delays (AGN-DOC-19)", "Alert rule tests"],
             ["A10 Mishandling of Exceptional Conditions", "Fail closed on authorization errors; uniform error bodies without stack traces (PLT_INTERNAL); timeouts and fallbacks (AGN-DOC-19)", "Failure-injection tests"]],
            [0.25, 0.53, 0.22]),
          T(["Upload rule (NFR-PLT-SEC-005)", "Design"],
            [["Type", "Decided by content signature, not the file name or declared type; JPEG and PNG for images, PDF for documents, WebM, WAV and M4A for audio"],
             ["Size and pixels", "Size limits per purpose; images over 40 megapixels refused before decoding (decompression bombs)"],
             ["Re-encoding", "Images re-encoded without metadata (BR-DIS-001); PDFs rendered to images for reviewers instead of opened in the browser"],
             ["Serving", "Signed URLs valid 10 minutes with Content-Disposition attachment and nosniff"]],
            [0.25, 0.75], bold_first=True),
          H1("10. Supply Chain"),
          T(["Control", "Design (NFR-PLT-SEC-007)"],
            [["Python and npm dependencies", "Lock files with hashes (uv, pnpm); weekly update pull requests; pip-audit and npm audit in CI"],
             ["Container images", "Base images pinned by digest; Trivy scan; no critical or high findings at release"],
             ["SBOM", "Syft SPDX SBOM per image attached to each release"],
             ["Models", "Downloaded by script from pinned revisions; SHA-256 of every file recorded in the model manifest and checked before loading; only safetensors, ONNX and GGUF formats"],
             ["Licences", "Licence check in CI for dependencies and the model manifest (ADR-018)"]],
            [0.22, 0.78], bold_first=True),
          PageBreak()]

story += [H1("11. Prototype Validation"),
          P("proto/security_tests.py runs real cryptography (Argon2id, Ed25519 JWTs), a real Redis server for revocation, "
            "the refresh-token queries on a copy of the identity database in PostgreSQL 16, the authorization matrix "
            "generated from the AGN-DOC-06 endpoint list, service tokens checked against the AGN-DOC-05 call table, "
            "upload validation, and a secret scan of the project files."),
          T(["Check", "Ref", "Result", "Detail"],
            [[r["test"], r["ref"], "Pass" if r["ok"] else "Fail", r["detail"]] for r in SR], [0.3, 0.17, 0.08, 0.45]),
          P("Finding applied: revocation keys checked by the gateway (§4.4).", "small"),
          H1("12. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-SEC-01", "Age confirmation at registration (no parental-consent flow)", "Decided 20 Dec 2026: not added while undeployed; revisit with OQ-SEC-02"],
             ["OQ-SEC-02", "Legal review of DPDP obligations before any real deployment", "Before deployment"],
             ["OQ-DIS-01", "Licence of weights trained on CC-BY-SA data", "Legal review (AGN-DOC-16)"]],
            [0.13, 0.57, 0.3])]

if MAIN:
    build(doc, story)
    print("ok")
