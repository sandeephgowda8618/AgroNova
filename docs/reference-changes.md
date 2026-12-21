# Reference changes log

The AGN-DOC reference set in `docs/reference/` is the specification. When implementation finds a gap or a
contradiction, the decision is recorded here with the document that must be revised, so code and documents stay
consistent (AGN-DOC-01 §1.2: the blueprint, then the owning document, is revised and versioned).

| ID | Date | Document · section | Gap found | Decision (implemented) | Doc revision |
|---|---|---|---|---|---|
| RC-001 | 2026-12-21 | AGN-DOC-06 §8.2 `identity.user.registered.v1` | `profiles.display_name` is NOT NULL (AGN-DOC-09) but the registration event carries no display name, so profile-service cannot create the profile | Add optional `display_name?` to the payload (additive, backward compatible per AGN-DOC-06 §2) | Pending: AGN-DOC-06 v1.3 |
| RC-002 | 2026-12-21 | AGN-DOC-01 §8, ADR-003 | Kong OSS cannot verify EdDSA tokens at the gateway | Services verify tokens; Kong does routing, limits, request IDs (ADR-019) | Pending: AGN-DOC-05 / AGN-DOC-20 note |
| RC-003 | 2026-12-21 | AGN-DOC-09 profile `crops` / `districts` | Reference data content not specified (only synthetic seed in the generator) | Crops from PRD §4.4 and AGN-DOC-16 classes plus common Karnataka crops (out of scope flags false); all 31 Karnataka districts with headquarters coordinates as centroids; other states added with the AGN-DOC-17 market list | Pending: AGN-DOC-09 appendix |
| RC-004 | 2026-12-21 | AGN-DOC-05 §6.1 call table; AGN-DOC-06 §7 Media | Missing calls: speech-language-service must read audio by `media_id` (Transcribe) and store synthesised audio (Synthesize returns `media_id`); disease-service needs Synthesize for API-08-004; messaging-service needs signed URLs for message media it authorises | Added SVC-07 → SVC-15 (GetObject, PutObject), SVC-08 → SVC-07 (Synthesize, Translate), SVC-13 → SVC-15 (GetSignedUrl); new `Media.PutObject` rpc. Encoded in `contracts/call_table.json` | Pending: AGN-DOC-05 §6.1, AGN-DOC-06 §7 |
