# Architecture & API Reference — ChatGPT PDF Studio

> **Internal Package Note:** **ChatGPT PDF Studio** is powered by the internal `pce` Python package (`__version__ = "0.1.0"`, legacy internal name *Project Continuity Engine*) and the Chrome Manifest V3 extension (`extension/manifest.json`, `version = "1.12.0"`). All internal module names, CLI flags, API paths, and database table names are preserved verbatim below.

---

## 1. High-Level System Architecture

```mermaid
flowchart TD
    WebApp["ChatGPT Web Application<br/>(chatgpt.com / chat.openai.com)"]
    subgraph Ext["Chrome Extension MV3 (extension/)"]
        Direct["Direct Capture Engine<br/>direct_snapshot.js + direct_snapshot_core.js<br/>+ direct_resilience.js"]
        DomCap["DOM / Assisted / Sweep Capture<br/>capture.js + dom_adapter.js + virtualized_capture.js<br/>+ recovery_logic.js + auto_sweep.js"]
        SW["Service Worker & Guards<br/>background.js + session_guard.js + cdp_wheel.js<br/>+ popup.html / popup.js"]
    end
    HTTP["Local HTTP Loopback<br/>http://127.0.0.1:8765<br/>(X-PCE-Token / Bearer, Host & Origin Checks)"]
    Backend["Python Backend<br/>pce/server.py (PceServer, RequestHandler)<br/>CLI: pce/__main__.py | MCP: pce/tools.py, mcp_stdio.py"]
    Integrity["Content Integrity, Provenance & Identity Engine<br/>conversation_identity.py + provenance.py<br/>+ content_fidelity.py + completeness_audit.py"]
    DB[("SQLite WAL Database<br/>pce/store.py<br/>pce_data/continuity.sqlite3")]
    Reconstruct["Conversation Reconstruction & Evidence Engine<br/>evidence_engine.py + continuity_reconstruction.py<br/>+ optional_summary.py + full_analysis.py<br/>+ quality_summary.py + handoff.py (+ optional semantic.py)"]
    Export["PDF & JSON Export Engine<br/>archive_first.py + readable_export.py<br/>+ pdf_export.py + one_click.py"]
    Dashboard["Local Web Dashboard<br/>pce/ui/index.html + app.js + style.css"]

    WebApp -->|"Opt-in read-only API / DOM"| Direct
    WebApp -->|"Opt-in DOM MutationObserver / Scroll"| DomCap
    Direct -->|"chrome.runtime.sendMessage"| SW
    DomCap -->|"chrome.runtime.sendMessage"| SW
    SW -->|"POST /api/ingest, /api/recovery,<br/>/api/provenance/*, /api/content/*"| HTTP
    HTTP --> Backend
    Backend --> Integrity
    Integrity --> DB
    DB --> Reconstruct
    DB --> Export
    Reconstruct --> Export
    Export -->|"JSON / PDF / MD / TXT<br/>in pce_data/exports/"| Dashboard
    Dashboard <-->|"Authenticated Loopback API<br/>(/api/conversations, /api/identity/*, /api/verified_download)"| HTTP
```

---

## 2. Module Inventory

### Chrome Extension (`extension/`)

| File | Role |
| --- | --- |
| `manifest.json` | Manifest V3 definition (`permissions`: `alarms`, `debugger`, `storage`, `tabs`; `ISOLATED` world content scripts). |
| `background.js` | MV3 Service Worker: loopback HTTP client with `Retry-After` handling, recovery coordinator, `pce-direct-snapshot-watchdog` 1-minute alarm, and tab lifecycle listeners. |
| `session_guard.js` | Exclusive per-browser recovery lease coordinator backed by `chrome.storage.session`. |
| `cdp_wheel.js` | Bounded `chrome.debugger` controller restricted solely to `Input.dispatchMouseEvent` (`mouseWheel`) on an authorized ChatGPT recovery tab. |
| `direct_snapshot_core.js` | Read-only parser for ChatGPT active branch (`mapping` / `current_node`) and paginated `messages` endpoints (`PAGE_SIZES = [100, 30, 10]`, `MAX_MESSAGES = 15000`, `MAX_CORPUS_CHARS = 24000000`), plus `crypto.subtle` SHA-256 node hashing. |
| `direct_resilience.js` | Pure retryability, terminal state, and auto-resume (`resumeCount < 3`) classification rules. |
| `direct_snapshot.js` | Executes direct acquisition in the active ChatGPT tab, staging `/api/ingest`, `/api/recovery`, `/api/provenance/*`, and `/api/content/*` uploads. |
| `dom_adapter.js` | Read-only DOM selectors for ChatGPT turns and bounded message-local `"Show more"` expansion during dedicated recovery. (Contains provisional Gemini selector stubs; Gemini is not production-ready.) |
| `recovery_logic.js` | Chronology stitching (`mergeChronology`), scrollable viewport candidate ranking (`scrollCandidates`, `verifiedTimeline`), negative `scrollTop` support, and sweep diagnostics. |
| `virtualized_capture.js` | Scoped `MutationObserver` capturing turns before virtualizer unmount/recycling. |
| `auto_sweep.js` | Bounded scroll tracker (`createTracker`) and DOM hydration settle helper (`settle`). |
| `capture.js` | Passive `MutationObserver` scan, opt-in manual scroll assisted capture, and experimental CDP sweep runner with memory-bounded `queuedTurns` (`600` items / `12 MB`). |
| `popup.html`, `popup.js` | Extension configuration popup, capture mode selector, live status display, and identity-bound dashboard launcher. |

### Python Backend (`pce/`)

| File | Role |
| --- | --- |
| `pce/__init__.py` | Package metadata (`__version__ = "0.1.0"`). |
| `pce/__main__.py` | CLI entry point (`serve`, `token`, `projects`, `conversations`, `export`, `verify`, `checkpoint`, `import`, `import-chatgpt`, `preview-chatgpt-export`, `import-full-chatgpt`, `analyze-full`, `semantic`). |
| `pce/server.py` | Loopback `ThreadingHTTPServer` (`PceServer`) and `RequestHandler`, including automatic idle export background worker. |
| `pce/store.py` | SQLite WAL persistence engine (`Store`), pairing token generator/reader, message upsert with SHA-256 deduplication and revision history, recovery recording, and search. |
| `pce/conversation_identity.py` | Deterministic `conversation_uid` (SHA-256 of `[project_id, source, external_id]`), `PCE-<16-HEX>` identity code, and fail-closed `verify_identity()`. |
| `pce/provenance.py` | Staged metadata-only ChatGPT node-graph capture (`provider_snapshots`, `provider_nodes`, `provider_message_links`) and `dom_alias` reconciliation. |
| `pce/content_fidelity.py` | Staged text-node persistence (`provider_content_runs`, `provider_text_nodes`), byte/SHA-256 verification against `provider_nodes`, and `Provider_Transcript.txt` generation. |
| `pce/completeness_audit.py` | Non-destructive local archive & provenance audit producing `Completeness_Audit.json` and `Completeness_Audit.md`. |
| `pce/archive_first.py` | Atomic archive-first exporter creating `Conversation_Complete.pdf`, `Conversation_Diagnostic.pdf`, `Conversation_Full_Archive.json`, and `Capture_Manifest.json`. |
| `pce/readable_export.py` | ReportLab human-readable transcript PDF renderer (`ReadablePDF`) with fenced code blocks, Markdown tables, DIL sanitization, inline data images, and optional math rendering. |
| `pce/evidence_engine.py` | Deterministic node coverage accounting, causal tool call/result pairing, potential truncation flags, version mentions, and candidate decision indexing. |
| `pce/continuity_reconstruction.py` | Deterministic, citation-backed technical continuity report (`Project_Continuity_Report.pdf`/`.md`), `Project_State.json`, and `Continuity_Prompt_v16.txt`. |
| `pce/optional_summary.py` | User-triggered summary wrapper ensuring the full archive is committed first and never discarded on summary errors. |
| `pce/one_click.py` | Combined archive-first + continuity bundle endpoint handler (`/api/full_bundle`). |
| `pce/full_analysis.py` | Full corpus scanner and optional hierarchical Ollama map/reduce analyzer (`analyze_all`). |
| `pce/continuity.py`, `pce/quality_summary.py`, `pce/handoff.py`, `pce/pdf_export.py` | Legacy/compatibility deterministic digest, handoff Markdown/JSON, and ReportLab summary/transcript PDF generators. |
| `pce/importers.py`, `pce/full_history.py` | Offline importers for official ChatGPT `conversations*.json` and account export `.zip` archives. |
| `pce/semantic.py` | Optional local Ollama loopback (`http://127.0.0.1:11434`) semantic checkpoint generator. |
| `pce/tools.py`, `pce/mcp_stdio.py` | Prototype MCP tool registry and JSON-RPC 2.0 dispatcher over stdio and `POST /mcp`. |
| `pce/ui/` (`index.html`, `app.js`, `style.css`) | Local web dashboard served from `http://127.0.0.1:8765` (simple mode by default; `/?advanced=1` for diagnostic/audit/checkpoint panels). |

---

## 3. SQLite Database Schema

SQLite runs in WAL mode (`PRAGMA journal_mode=WAL`) with `PRAGMA foreign_keys = ON` in `pce_data/continuity.sqlite3`.

### Core Tables (`pce/store.py`)

- **`projects`**: `project_id TEXT PRIMARY KEY`, `created_at TEXT`, `updated_at TEXT`
- **`conversations`**: `id INTEGER PRIMARY KEY`, `project_id TEXT REFERENCES projects`, `source TEXT`, `external_id TEXT`, `title TEXT`, `url TEXT`, `first_seen_at TEXT`, `last_seen_at TEXT`, `UNIQUE(project_id, source, external_id)`
- **`messages`**: `id INTEGER PRIMARY KEY`, `conversation_id INTEGER REFERENCES conversations`, `message_key TEXT`, `role TEXT`, `content TEXT`, `content_hash TEXT`, `created_at TEXT`, `updated_at TEXT`, `source_order INTEGER`, `UNIQUE(conversation_id, message_key)`
- **`message_revisions`**: `id INTEGER PRIMARY KEY`, `message_id INTEGER REFERENCES messages`, `content TEXT`, `recorded_at TEXT`
- **`checkpoints`**: `id INTEGER PRIMARY KEY`, `project_id TEXT REFERENCES projects`, `title TEXT`, `content TEXT`, `origin TEXT`, `created_at TEXT`
- **`exports`**: `id INTEGER PRIMARY KEY`, `project_id TEXT REFERENCES projects`, `export_mode TEXT`, `path TEXT`, `created_at TEXT`
- **`recovery_runs`**: `id INTEGER PRIMARY KEY`, `conversation_id INTEGER REFERENCES conversations`, `recorded_at TEXT`, `outcome TEXT`, `reached_top INTEGER`, `steps INTEGER`, `observed_count INTEGER`, `matched_count INTEGER`

### Provider Provenance & Content Tables (`pce/provenance.py`, `pce/content_fidelity.py`)

- **`provider_snapshots`**: `run_id TEXT PRIMARY KEY`, `conversation_id INTEGER REFERENCES conversations`, `recorded_at TEXT`, `state TEXT CHECK(state IN ('collecting','committed'))`, `capture_mode TEXT`, `page_count INTEGER`, `expected_nodes INTEGER`, `expected_text_messages INTEGER`, `actual_nodes INTEGER`, `branch_verified INTEGER`, `pagination_finished INTEGER`, `current_node TEXT`, `snapshot_summary TEXT`
- **`provider_nodes`**: `run_id TEXT REFERENCES provider_snapshots`, `provider_id TEXT`, `parent_id TEXT`, `node_order INTEGER`, `role TEXT`, `channel TEXT`, `recipient_class TEXT`, `created_seconds REAL`, `updated_seconds REAL`, `active_branch INTEGER`, `visually_hidden INTEGER`, `text_chars INTEGER`, `text_sha256 TEXT`, `attachment_count INTEGER`, `nontext_parts INTEGER`, `content_kinds TEXT`, `PRIMARY KEY(run_id, provider_id)`, `UNIQUE(run_id, node_order)`
- **`provider_message_links`**: `run_id TEXT REFERENCES provider_snapshots`, `message_id INTEGER REFERENCES messages`, `provider_id TEXT`, `link_kind TEXT CHECK(link_kind IN ('exact','dom_alias'))`, `text_hash_equal INTEGER`, `PRIMARY KEY(run_id, message_id)`
- **`provider_content_runs`**: `run_id TEXT PRIMARY KEY REFERENCES provider_snapshots`, `state TEXT CHECK(state IN ('collecting','committed'))`, `expected_count INTEGER`, `actual_count INTEGER`, `stored_bytes INTEGER`
- **`provider_text_nodes`**: `run_id TEXT REFERENCES provider_content_runs`, `provider_id TEXT`, `content_kind TEXT`, `text_body TEXT`, `text_sha256 TEXT`, `PRIMARY KEY(run_id, provider_id)`, `FOREIGN KEY(run_id, provider_id) REFERENCES provider_nodes(run_id, provider_id)`

---

## 4. Loopback HTTP API & MCP Reference

All private endpoints require `X-PCE-Token` or `Authorization: Bearer <token>` and restrict `Host` to `127.0.0.1` / `localhost`.

### `GET` Endpoints (`pce/server.py`)

| Endpoint | Auth | Purpose |
| --- | --- | --- |
| `/`, `/index.html`, `/app.js`, `/style.css` | Public (loopback) | Serves the local web dashboard static assets with strict CSP. |
| `/health` | Public (loopback) | Returns `{"status": "ok", "version": "0.4.0", "mode": "loopback-only"}`. |
| `/api/projects` | Token | Lists archived projects with conversation, message, and checkpoint counts. |
| `/api/conversations?project_id=...` | Token | Lists conversations in a project, decorated with `conversation_uid` and `identity_code`. |
| `/api/state?project_id=...` | Token | Returns extractive project digest (`handoff.digest`). |
| `/api/download?project_id=...&file=...&conversation_db_id=...` | Token | Downloads allowlisted export artifacts. |
| `/api/verified_download?project_id=...&conversation_db_id=...&conversation_uid=...&file=...` | Token + UID check | Fail-closed identity-verified download returning `X-PCE-Conversation-UID` header. |

### `POST` Endpoints (`pce/server.py`)

| Endpoint | Purpose |
| --- | --- |
| `/api/ingest` | Upserts 1–100 messages per batch (`rate limit: 180 req/min`), archiving modified bodies into `message_revisions`. |
| `/api/recovery` | Persists browser-observed message key order (`source_order`) and `recovery_runs` telemetry. |
| `/api/provenance/begin`, `/batch`, `/commit` | Stages and commits allowlisted `provider_nodes` metadata (`1..750` nodes/batch). |
| `/api/content/begin`, `/batch`, `/commit` | Stages and commits verified `provider_text_nodes` (`1..32` records/batch, `<= 1.5 MB`/batch). |
| `/api/content/export` | Generates `Provider_Transcript.txt`. |
| `/api/identity/full_archive` | Verifies `conversation_uid` and runs `archive_first.export_full`. |
| `/api/identity/summary_only` | Verifies `conversation_uid` and runs `optional_summary.generate`. |
| `/api/full_archive` | Runs `archive_first.export_full` directly. |
| `/api/full_bundle` | Runs `one_click.generate` (archive-first + evidence index + continuity report). |
| `/api/summary_only` | Runs `optional_summary.generate`. |
| `/api/evidence` | Generates `Provider_Evidence_Index.json` and `Provider_Evidence_Report.md`. |
| `/api/audit` | Runs `completeness_audit.write_audit` (`Completeness_Audit.json` / `.md`). |
| `/api/export` | Legacy `pdf_export.export_pdf` (summary or full transcript PDF). |
| `/api/analyze` | Runs `full_analysis.analyze_all` (full scan + optional local Ollama map/reduce). |
| `/api/checkpoint` | Stores a manual checkpoint in `checkpoints`. |
| `/api/verify` | Returns internal consistency summary (`handoff.verification`). |
| `/mcp` | Prototype JSON-RPC 2.0 MCP endpoint (`initialize`, `ping`, `tools/list`, `tools/call`). |

### CLI & Local MCP Stdio (`pce/__main__.py`, `pce/mcp_stdio.py`)

- **CLI entry point:** `.\.venv\Scripts\python.exe -m pce <command>`
- **MCP stdio server:** `.\.venv\Scripts\python.exe -m pce.mcp_stdio` (uses `PCE_HOME` env var, defaults to `pce_data`), exposing `list_projects`, `get_project_state`, `search_archive`, `save_checkpoint`, `generate_handoff`, `export_project_pdf`, and `verify_continuity`.
