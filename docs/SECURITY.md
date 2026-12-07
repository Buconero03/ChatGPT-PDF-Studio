# Security and Privacy Architecture — ChatGPT PDF Studio

> **Internal Package Note:** **ChatGPT PDF Studio** runs on the internal `pce` Python package and Chrome extension (`extension/manifest.json` `version = "1.12.0"`).

---

## 1. Local-First Security Boundaries

- **Strict Loopback Binding (`pce/server.py`):** `PceServer.__init__` accepts only `127.0.0.1` or `localhost` and raises a `ValueError` for any non-loopback address. Default endpoint: `http://127.0.0.1:8765`.
- **Pairing Token Authentication (`pce/store.py`, `pce/server.py`):**
  - On first startup, `Store.token()` creates `<PCE_HOME>/.local_access_token` (`secrets.token_urlsafe(36)`, exclusive file creation, `0o600` permissions on POSIX).
  - All private `/api/*` and `/mcp` endpoints enforce constant-time `hmac.compare_digest` verification via `X-PCE-Token` or `Authorization: Bearer`.
- **Host, Origin, and CSP Enforcement (`pce/server.py`):**
  - `RequestHandler._precheck()` rejects unexpected `Host` headers (HTTP `403`) and restricts CORS `Origin` headers to `chrome-extension://*` or `http://127.0.0.1:<port>`.
  - Dashboard HTML/JS/CSS responses include `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, and `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'`.
- **Rate Limiting & Payload Bounds (`pce/server.py`):**
  - `POST` requests require `Content-Length <= 2,000,000` bytes; `Transfer-Encoding: chunked` is rejected (HTTP `411`).
  - Rolling 60-second per-path rate limits: `180` requests/min for `/api/ingest` and `/api/content/batch`, and `60` requests/min for all other `POST` paths (returning HTTP `429` with `Retry-After`).
- **Chrome MV3 Isolation & Scoped Permissions (`extension/manifest.json`):**
  - Content scripts execute in `world: "ISOLATED"`. No script is injected into the page context, and no `fetch`, `XMLHttpRequest`, `WebSocket`, or React state monkeypatching is performed.
  - Host permissions are restricted to `https://chatgpt.com/*`, `https://chat.openai.com/*`, `https://gemini.google.com/*`, and `http://127.0.0.1:8765/*`.
  - Declared permissions (`alarms`, `debugger`, `storage`, `tabs`): `debugger` is used solely by `extension/cdp_wheel.js` to dispatch `Input.dispatchMouseEvent` (`mouseWheel`) on an active authorized ChatGPT recovery tab; `Runtime.evaluate`, `Network`, and `Fetch` CDP domains are never invoked.
- **Ephemeral Browser Session Credentials (`extension/direct_snapshot.js`):**
  - Direct capture calls same-origin `GET /api/auth/session` to authorize same-origin `GET /backend-api/...` reads inside the browser tab.
  - In-memory `bearer` and `accountId` variables are cleared in `finally` blocks and are never sent to `127.0.0.1:8765` or persisted in SQLite.
- **Input, Path, and Markup Safety:**
  - `project_id` is validated against `^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$` and download filenames are strictly allowlisted.
  - ReportLab paragraph text is HTML-escaped, NUL bytes are stripped, and diagnostic excerpt helpers (`evidence_engine.py`, `continuity_reconstruction.py`, `continuity.py`, `quality_summary.py`) redact common secret/token patterns (`sk-...`, `AIza...`, `gh*_...`, `Bearer ...`, `pairing token`).

---

## 2. Known Security & Privacy Limitations

1. **No Encryption at Rest:** `pce_data/continuity.sqlite3`, `pce_data/.local_access_token`, and exported JSON/PDF/Markdown files are stored unencrypted on disk. Protect the host machine with OS-level encryption (e.g., Windows BitLocker) and restrictive user permissions.
2. **Browser Token Storage:** The local dashboard stores the pairing token in `sessionStorage`, while the Chrome extension stores it in `chrome.storage.local`. Anyone with access to the OS user session or browser profile can read stored conversations and tokens.
3. **Provider Acquisition Boundaries:** Direct capture relies on internal ChatGPT web endpoints (`/backend-api/conversation/...`) that are not guaranteed by OpenAI and may fail with HTTP `401`/`403`/`429` or format changes. DOM capture can only observe turns rendered into the viewport.
4. **Prototype MCP Endpoint:** The local `/mcp` JSON-RPC endpoint is intended exclusively for loopback testing; it has no OAuth layer and must never be forwarded or exposed to the public Internet.
5. **No Official Affiliation:** ChatGPT PDF Studio is an independent local tool and has no official affiliation with, review by, or endorsement from OpenAI or Google.
