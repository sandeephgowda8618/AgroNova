# AgroNova web client

React 19, TypeScript, Tailwind CSS v4 and Vite; a PWA in English, Hindi, Kannada, Telugu and Tamil. Every call
goes through the Kong gateway (`/api/v1`, `/ws`). Commands are in the repository README ("Web client").

| Path | What it holds |
|---|---|
| `src/lib/` | API client (in-memory access token, single shared refresh), SSE reader, chat socket and IndexedDB outbox, media upload, formatting, React Query hooks |
| `src/pages/` | One screen per route (assistant, diagnose, prices, community, dealers, chats, notifications, profile, admin) |
| `src/components/` | Layout, chart, shared UI; `reactbits/` holds the two React Bits effects, loaded lazily |
| `src/i18n/` | i18next setup; `locales/*.json` are flat key files (en generated, others machine-translated, review pending) |
| `scripts/i18n-extract.mjs` | Builds en.json from `t('key', 'Default')` calls; `--check` fails the build on untranslated strings |
| `e2e/` | Playwright journeys with an in-browser API mock, at 360 px and desktop, with axe scans |

Design tokens (colours, radii, type) live in `src/styles.css`. The display face is Fraunces (OFL), and the data
colour `#20835f` passed the dataviz contrast checks.
