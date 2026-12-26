# Changelog

Platform releases (AGN-DOC-21 §4: calendar version `YYYY.MM.N`). Each component keeps its own semantic-version
changelog next to its code (`services/<service>/CHANGELOG.md`, `frontend/CHANGELOG.md`), generated from Conventional
Commits by `tools/release.py`.

## 2026.12.0 (2026-12-26)

The first platform release. Every component starts at **1.0.0**.

| Component | Version | Component | Version |
|---|---|---|---|
| identity-service | 1.0.0 | knowledge-service | 1.0.0 |
| profile-service | 1.0.0 | llm-inference-service | 1.0.0 |
| media-service | 1.0.0 | speech-language-service | 1.0.0 |
| market-data-service | 1.0.0 | disease-service | 1.0.0 |
| community-service | 1.0.0 | forecasting-service | 1.0.0 |
| dealer-service | 1.0.0 | assistant-service | 1.0.0 |
| messaging-service | 1.0.0 | frontend | 1.0.0 |
| notification-service | 1.0.0 | agn-common (shared library) | 1.0.0 |

Contracts: REST `/api/v1`, gRPC `agronova.*.v1`, 25 event types `*.v1` (CloudEvents 1.0). Model champions and schema
heads are listed in the platform manifest attached to the GitHub Release.

### Highlights

- **Ask** answers farming questions in English, Hindi, Kannada, Tamil and Telugu, typed or spoken, from official
  agricultural guides only, with a numbered source for every sentence; it says so when the guides do not cover a question.
- **Diagnose** identifies 10 tomato and maize leaf conditions from a photo with calibrated confidence, and refuses
  blurred or non-leaf photos instead of guessing.
- **Prices** shows daily mandi prices for 6 crops at 28 markets with weekly and monthly forecasts, local weather,
  soil and crop statistics.
- **Community**, **Dealers** and **Chats** connect farmers with each other, verified experts and licensed input
  dealers, with moderation, ratings that require a real conversation, and in-app messaging.
- All 13 AI models (12 open pretrained models and the leaf classifier trained here) run locally in Docker on one
  machine, CPU only.

### Since the last development snapshot

- Ask: Qwen3.5-4B replaces Qwen3-1.7B; table rows are indexed as their own passages; follow-up questions keep the
  crop being discussed; answers keep every supported sentence (RC-049).
- Latency benchmark with k6, stored per run and shown in the README (RC-050).
- Diagnosis guidance shown as headings and bullet points, with the diagnosed disease first.
- Community feed filtered to the farmer's language by default (UC-COM-04).
- CI repaired; release, platform-release and nightly workflows added (RC-051).
